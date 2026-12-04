'use strict';

// Injected via Electron webContents.insertCSS + executeJavaScript so it works on
// any site (including strict CSP pages like 127.0.0.1:8765 and github.com) without
// creating inline <style> tags or style="..." attributes.

const ANNOTATOR_CSS = `
#veecoAnnRoot, #veecoAnnRoot * {
  box-sizing: border-box !important;
  font-family: -apple-system, BlinkMacSystemFont, "SF Pro Text", "Segoe UI", Roboto, sans-serif !important;
}
#veecoAnnRoot {
  position: fixed !important;
  inset: 0 !important;
  z-index: 2147483645 !important;
  pointer-events: none !important;
  user-select: none !important;
  -webkit-user-select: none !important;
}
#veecoAnnBackdrop {
  position: fixed !important;
  inset: 0 !important;
  pointer-events: auto !important;
  cursor: crosshair !important;
  background: transparent !important;
}
#veecoAnnRoot.is-passthrough #veecoAnnBackdrop,
#veecoAnnRoot.is-capturing #veecoAnnBackdrop {
  pointer-events: none !important;
}
#veecoAnnRoot.is-capturing #veecoAnnBanner,
#veecoAnnRoot.is-capturing #veecoAnnHover,
#veecoAnnRoot.is-capturing #veecoAnnHoverTag,
#veecoAnnRoot.is-capturing #veecoAnnDrag,
#veecoAnnRoot.is-capturing #veecoAnnComposer {
  display: none !important;
}
#veecoAnnBanner {
  position: fixed !important;
  top: 12px !important;
  left: 50% !important;
  transform: translateX(-50%) !important;
  pointer-events: auto !important;
  display: flex !important;
  flex-direction: column !important;
  align-items: center !important;
  gap: 8px !important;
  z-index: 2147483647 !important;
}
.veeco-ann-hint {
  display: inline-flex !important;
  align-items: center !important;
  gap: 8px !important;
  padding: 8px 14px !important;
  border-radius: 12px !important;
  background: rgba(20, 22, 26, 0.92) !important;
  color: #f4f4f5 !important;
  font-size: 12px !important;
  line-height: 1.4 !important;
  font-weight: 500 !important;
  box-shadow: 0 8px 24px rgba(0, 0, 0, 0.24), 0 0 0 1px rgba(255, 255, 255, 0.08) !important;
  backdrop-filter: blur(10px) !important;
  white-space: nowrap !important;
}
.veeco-ann-hint.is-passthrough {
  background: rgba(37, 99, 235, 0.92) !important;
  color: #ffffff !important;
}
.veeco-ann-kbd {
  display: inline-flex !important;
  align-items: center !important;
  padding: 1px 6px !important;
  border-radius: 5px !important;
  background: rgba(255, 255, 255, 0.16) !important;
  color: #ffffff !important;
  font-size: 11px !important;
  font-weight: 600 !important;
  border: 1px solid rgba(255, 255, 255, 0.18) !important;
}
.veeco-ann-batch {
  display: inline-flex !important;
  align-items: center !important;
  gap: 6px !important;
  padding: 5px 8px 5px 12px !important;
  border-radius: 999px !important;
  background: rgba(255, 255, 255, 0.96) !important;
  color: #18181b !important;
  font-size: 12px !important;
  box-shadow: 0 8px 24px rgba(15, 23, 42, 0.16), 0 0 0 1px rgba(15, 23, 42, 0.08) !important;
}
.veeco-ann-batch[hidden] {
  display: none !important;
}
.veeco-ann-batch-count {
  font-weight: 600 !important;
  color: #2563eb !important;
  margin-right: 2px !important;
}
.veeco-ann-btn {
  appearance: none !important;
  border: 1px solid rgba(15, 23, 42, 0.12) !important;
  background: #ffffff !important;
  color: #18181b !important;
  border-radius: 999px !important;
  padding: 4px 10px !important;
  font-size: 12px !important;
  font-weight: 500 !important;
  line-height: 1.3 !important;
  cursor: pointer !important;
  transition: background 120ms ease, border-color 120ms ease !important;
}
.veeco-ann-btn:hover {
  background: #f4f4f5 !important;
}
.veeco-ann-btn.is-primary {
  background: #18181b !important;
  color: #ffffff !important;
  border-color: #18181b !important;
}
.veeco-ann-btn.is-primary:hover {
  background: #27272a !important;
}
.veeco-ann-btn.is-ghost {
  border-color: transparent !important;
  background: transparent !important;
  color: #52525b !important;
  padding: 4px 8px !important;
}
.veeco-ann-btn.is-ghost:hover {
  background: rgba(15, 23, 42, 0.06) !important;
  color: #18181b !important;
}
#veecoAnnHover {
  position: fixed !important;
  pointer-events: none !important;
  border: 1.5px solid #2563eb !important;
  background: rgba(37, 99, 235, 0.07) !important;
  border-radius: 3px !important;
  display: none !important;
}
#veecoAnnHover.is-show {
  display: block !important;
}
#veecoAnnHoverTag {
  position: fixed !important;
  pointer-events: none !important;
  display: none !important;
  max-width: 280px !important;
  overflow: hidden !important;
  text-overflow: ellipsis !important;
  white-space: nowrap !important;
  padding: 2px 7px !important;
  border-radius: 5px !important;
  background: #1d4ed8 !important;
  color: #ffffff !important;
  font-size: 11px !important;
  font-weight: 500 !important;
  line-height: 1.4 !important;
  box-shadow: 0 2px 8px rgba(29, 78, 216, 0.28) !important;
}
#veecoAnnHoverTag.is-show {
  display: block !important;
}
#veecoAnnDrag {
  position: fixed !important;
  pointer-events: none !important;
  border: 2px solid #2563eb !important;
  background: rgba(37, 99, 235, 0.1) !important;
  border-radius: 3px !important;
  display: none !important;
}
#veecoAnnDrag.is-show {
  display: block !important;
}
.veeco-ann-pin-box {
  position: fixed !important;
  pointer-events: none !important;
  border: 2px solid #2563eb !important;
  background: rgba(37, 99, 235, 0.06) !important;
  border-radius: 3px !important;
}
.veeco-ann-pin-box.is-active {
  border-color: #1d4ed8 !important;
  background: rgba(37, 99, 235, 0.09) !important;
}
.veeco-ann-pin-badge {
  position: fixed !important;
  pointer-events: auto !important;
  width: 24px !important;
  height: 24px !important;
  border-radius: 50% 50% 50% 3px !important;
  background: #2563eb !important;
  color: #ffffff !important;
  font-size: 11px !important;
  font-weight: 700 !important;
  display: flex !important;
  align-items: center !important;
  justify-content: center !important;
  box-shadow: 0 3px 10px rgba(37, 99, 235, 0.36), 0 0 0 2px #ffffff !important;
  cursor: pointer !important;
  padding: 0 !important;
  border: 0 !important;
}
.veeco-ann-pin-badge:hover {
  background: #1d4ed8 !important;
}
#veecoAnnComposer {
  position: fixed !important;
  pointer-events: auto !important;
  display: none !important;
  align-items: center !important;
  gap: 6px !important;
  min-width: 310px !important;
  max-width: 440px !important;
  padding: 6px 8px 6px 12px !important;
  border-radius: 999px !important;
  background: #ffffff !important;
  color: #18181b !important;
  box-shadow: 0 12px 32px rgba(15, 23, 42, 0.2), 0 0 0 1px rgba(15, 23, 42, 0.1) !important;
  z-index: 2147483647 !important;
}
#veecoAnnComposer.is-show {
  display: flex !important;
}
#veecoAnnInput {
  flex: 1 1 auto !important;
  min-width: 140px !important;
  border: 0 !important;
  outline: none !important;
  background: transparent !important;
  color: #18181b !important;
  font-size: 13px !important;
  line-height: 1.4 !important;
  padding: 4px 2px !important;
  margin: 0 !important;
}
#veecoAnnInput::placeholder {
  color: #a1a1aa !important;
}
.veeco-ann-ico-btn {
  appearance: none !important;
  border: 0 !important;
  background: transparent !important;
  color: #52525b !important;
  height: 28px !important;
  padding: 0 8px !important;
  border-radius: 999px !important;
  font-size: 12px !important;
  font-weight: 500 !important;
  display: inline-flex !important;
  align-items: center !important;
  justify-content: center !important;
  cursor: pointer !important;
  white-space: nowrap !important;
}
.veeco-ann-ico-btn:hover {
  background: #f4f4f5 !important;
  color: #18181b !important;
}
.veeco-ann-send-btn {
  appearance: none !important;
  border: 0 !important;
  width: 28px !important;
  height: 28px !important;
  border-radius: 50% !important;
  background: #18181b !important;
  color: #ffffff !important;
  font-size: 14px !important;
  font-weight: 700 !important;
  display: inline-flex !important;
  align-items: center !important;
  justify-content: center !important;
  cursor: pointer !important;
  flex-shrink: 0 !important;
}
.veeco-ann-send-btn:hover {
  background: #2563eb !important;
}
.veeco-ann-send-btn:disabled {
  background: #d4d4d8 !important;
  cursor: default !important;
}
`;

function buildAnnotatorScript(token) {
  const safeToken = JSON.stringify(String(token || ''));
  return `(function(){
  const PREFIX = '__VEECO_ANN_' + ${safeToken} + '__:';
  const emit = payload => {
    try { console.debug(PREFIX + JSON.stringify(payload)); } catch {}
  };
  if (typeof window.__veecoAnnDestroy === 'function') {
    try { window.__veecoAnnDestroy(); } catch {}
  }

  const root = document.createElement('div');
  root.id = 'veecoAnnRoot';
  const backdrop = document.createElement('div');
  backdrop.id = 'veecoAnnBackdrop';
  const hoverBox = document.createElement('div');
  hoverBox.id = 'veecoAnnHover';
  const hoverTag = document.createElement('div');
  hoverTag.id = 'veecoAnnHoverTag';
  const dragBox = document.createElement('div');
  dragBox.id = 'veecoAnnDrag';
  const pinsLayer = document.createElement('div');
  pinsLayer.id = 'veecoAnnPins';

  const banner = document.createElement('div');
  banner.id = 'veecoAnnBanner';
  const hint = document.createElement('div');
  hint.className = 'veeco-ann-hint';
  const hintSpan1 = document.createElement('span');
  hintSpan1.textContent = '单击元素或拖拽框选区域 · 按住';
  const kbd = document.createElement('span');
  kbd.className = 'veeco-ann-kbd';
  kbd.textContent = 'Space';
  const hintSpan2 = document.createElement('span');
  hintSpan2.textContent = '临时操作网页';
  hint.append(hintSpan1, kbd, hintSpan2);

  const batchBar = document.createElement('div');
  batchBar.className = 'veeco-ann-batch';
  batchBar.hidden = true;
  const batchCount = document.createElement('span');
  batchCount.className = 'veeco-ann-batch-count';
  const batchAttachBtn = document.createElement('button');
  batchAttachBtn.type = 'button';
  batchAttachBtn.className = 'veeco-ann-btn';
  batchAttachBtn.textContent = '带入对话';
  const batchSendBtn = document.createElement('button');
  batchSendBtn.type = 'button';
  batchSendBtn.className = 'veeco-ann-btn is-primary';
  batchSendBtn.textContent = '发送';
  const batchClearBtn = document.createElement('button');
  batchClearBtn.type = 'button';
  batchClearBtn.className = 'veeco-ann-btn is-ghost';
  batchClearBtn.textContent = '清空';
  batchBar.append(batchCount, batchAttachBtn, batchSendBtn, batchClearBtn);
  banner.append(hint, batchBar);

  const composer = document.createElement('div');
  composer.id = 'veecoAnnComposer';
  const input = document.createElement('input');
  input.id = 'veecoAnnInput';
  input.type = 'text';
  input.placeholder = '添加修改意见…';
  input.autocomplete = 'off';
  const pinBtn = document.createElement('button');
  pinBtn.type = 'button';
  pinBtn.className = 'veeco-ann-ico-btn';
  pinBtn.title = '暂存批注点并继续标注 (⌘Enter)';
  pinBtn.textContent = '+ 暂存';
  const attachBtn = document.createElement('button');
  attachBtn.type = 'button';
  attachBtn.className = 'veeco-ann-ico-btn';
  attachBtn.title = '将选区与意见带入 Veeco 输入框';
  attachBtn.textContent = '带入';
  const delBtn = document.createElement('button');
  delBtn.type = 'button';
  delBtn.className = 'veeco-ann-ico-btn';
  delBtn.title = '删除此标注';
  delBtn.textContent = '×';
  const sendBtn = document.createElement('button');
  sendBtn.type = 'button';
  sendBtn.className = 'veeco-ann-send-btn';
  sendBtn.title = '直接发送到当前对话 (Enter)';
  sendBtn.textContent = '↑';
  composer.append(input, pinBtn, attachBtn, delBtn, sendBtn);

  root.append(backdrop, hoverBox, hoverTag, dragBox, pinsLayer, banner, composer);
  (document.documentElement || document.body).appendChild(root);

  const cleanCls = el => Array.from(el.classList || []).filter(c => c && !c.startsWith('veeco-ann-')).slice(0, 6);
  const cssEsc = v => (window.CSS && typeof CSS.escape === 'function') ? CSS.escape(String(v)) : String(v).replace(/[^a-zA-Z0-9_-]/g, s => '\\\\' + s);
  const partFor = el => {
    const tag = (el.tagName || 'div').toLowerCase();
    if (el.id && !el.id.startsWith('veecoAnn')) {
      try { if (document.querySelectorAll('#' + cssEsc(el.id)).length === 1) return '#' + cssEsc(el.id); } catch {}
    }
    const cls = cleanCls(el).slice(0, 2);
    let sel = tag + (cls.length ? '.' + cls.map(cssEsc).join('.') : '');
    const keyAttrs = ['data-cmd', 'data-i18n', 'data-live-cmd', 'data-ctx-tab', 'data-key', 'name', 'aria-label'];
    for (const k of keyAttrs) {
      const val = el.getAttribute && el.getAttribute(k);
      if (val && val.length <= 48) {
        sel += '[' + k + '="' + String(val).replace(/\\\\/g, '\\\\\\\\').replace(/"/g, '\\\\"') + '"]';
        break;
      }
    }
    return sel;
  };
  const buildSelector = el => {
    if (!el || el.nodeType !== 1) return '';
    const p0 = partFor(el);
    if (p0.startsWith('#')) return p0;
    try { if (document.querySelectorAll(p0).length === 1) return p0; } catch {}
    const parts = [];
    let cur = el;
    for (let depth = 0; cur && cur.nodeType === 1 && depth < 5; depth++) {
      let part = partFor(cur);
      if (part.startsWith('#')) { parts.unshift(part); break; }
      const parent = cur.parentElement;
      if (parent) {
        const same = Array.from(parent.children).filter(ch => ch.tagName === cur.tagName);
        if (same.length > 1) part += ':nth-of-type(' + (same.indexOf(cur) + 1) + ')';
      }
      parts.unshift(part);
      const joined = parts.join(' > ');
      try { if (document.querySelectorAll(joined).length === 1) return joined; } catch {}
      cur = parent;
    }
    return parts.join(' > ');
  };
  const buildAncestors = el => {
    const out = [];
    let cur = el ? el.parentElement : null;
    for (let i = 0; cur && cur.nodeType === 1 && i < 3; i++) {
      const tag = (cur.tagName || '').toLowerCase();
      if (tag === 'html' || tag === 'body') break;
      const id = cur.id ? '#' + cur.id : '';
      const cls = cleanCls(cur).slice(0, 2).map(c => '.' + c).join('');
      out.unshift(tag + id + cls);
      cur = cur.parentElement;
    }
    return out;
  };
  const pickAttrs = el => {
    const out = {};
    const names = ['data-cmd', 'data-i18n', 'data-key', 'data-live-cmd', 'data-ctx-tab', 'role', 'aria-label', 'name', 'type', 'placeholder'];
    for (const k of names) {
      const v = el.getAttribute && el.getAttribute(k);
      if (v) out[k] = String(v).trim().slice(0, 80);
    }
    return out;
  };
  const pickStyles = el => {
    const cs = window.getComputedStyle(el);
    if (!cs) return {};
    const raw = {
      display: cs.display,
      position: cs.position !== 'static' ? cs.position : '',
      fontSize: cs.fontSize,
      fontWeight: cs.fontWeight !== '400' ? cs.fontWeight : '',
      color: cs.color,
      backgroundColor: (cs.backgroundColor && cs.backgroundColor !== 'rgba(0, 0, 0, 0)' && cs.backgroundColor !== 'transparent') ? cs.backgroundColor : '',
      padding: (cs.padding && cs.padding !== '0px') ? cs.padding : '',
      margin: (cs.margin && cs.margin !== '0px') ? cs.margin : '',
      gap: (cs.gap && cs.gap !== 'normal' && cs.gap !== '0px') ? cs.gap : '',
      borderRadius: (cs.borderRadius && cs.borderRadius !== '0px') ? cs.borderRadius : '',
      zIndex: (cs.zIndex && cs.zIndex !== 'auto') ? cs.zIndex : '',
    };
    const out = {};
    for (const [k, v] of Object.entries(raw)) {
      if (v) out[k] = String(v);
    }
    return out;
  };
  const getPageMeta = () => ({
    url: String(location.href || ''),
    title: String(document.title || ''),
    viewport: {
      width: Math.max(1, window.innerWidth || document.documentElement.clientWidth || 1),
      height: Math.max(1, window.innerHeight || document.documentElement.clientHeight || 1),
      dpr: Number(window.devicePixelRatio || 1),
    },
  });
  const serializeEl = (el, withStyles) => {
    const r = el.getBoundingClientRect();
    const vw = Math.max(1, window.innerWidth || 1);
    const vh = Math.max(1, window.innerHeight || 1);
    const txt = String(el.innerText || el.textContent || el.value || (el.getAttribute && el.getAttribute('aria-label')) || '').replace(/\\s+/g, ' ').trim().slice(0, 120);
    const base = {
      tag: (el.tagName || 'div').toLowerCase(),
      id: el.id || '',
      classes: cleanCls(el),
      selector: buildSelector(el),
      ancestors: buildAncestors(el),
      attrs: pickAttrs(el),
      text: txt,
      rect: { x: Math.round(r.left), y: Math.round(r.top), width: Math.round(r.width), height: Math.round(r.height) },
      norm: {
        rx: Math.max(0, Math.min(1, r.left / vw)),
        ry: Math.max(0, Math.min(1, r.top / vh)),
        rw: Math.max(0, Math.min(1, r.width / vw)),
        rh: Math.max(0, Math.min(1, r.height / vh)),
      },
    };
    if (withStyles) base.styles = pickStyles(el);
    return base;
  };
  const elementAt = (cx, cy) => {
    backdrop.style.pointerEvents = 'none';
    let list = [];
    try { list = document.elementsFromPoint(cx, cy) || []; } finally {
      if (!passthrough) backdrop.style.pointerEvents = 'auto';
    }
    let el = list.find(n => n && n.nodeType === 1 && !root.contains(n) && n.tagName !== 'HTML' && n.tagName !== 'BODY') || null;
    let guard = 0;
    while (el && el.shadowRoot && guard++ < 6) {
      const inner = el.shadowRoot.elementsFromPoint ? el.shadowRoot.elementsFromPoint(cx, cy) : [];
      const next = inner.find(n => n && n !== el && n.nodeType === 1);
      if (!next) break;
      el = next;
    }
    return el;
  };
  const inspectRect = (bx, by, bw, bh) => {
    const vw = Math.max(1, window.innerWidth || 1);
    const vh = Math.max(1, window.innerHeight || 1);
    const bRight = bx + bw;
    const bBottom = by + bh;
    const bArea = Math.max(1, bw * bh);
    const all = document.querySelectorAll('body *');
    const maxScan = Math.min(all.length, 2400);
    const cands = [];
    for (let i = 0; i < maxScan; i++) {
      const el = all[i];
      if (!el || el.nodeType !== 1 || root.contains(el)) continue;
      const tag = (el.tagName || '').toLowerCase();
      if (tag === 'script' || tag === 'style' || tag === 'noscript' || tag === 'meta' || tag === 'link') continue;
      const r = el.getBoundingClientRect();
      if (r.width < 4 || r.height < 4) continue;
      const ix = Math.max(0, Math.min(bRight, r.right) - Math.max(bx, r.left));
      const iy = Math.max(0, Math.min(bBottom, r.bottom) - Math.max(by, r.top));
      if (ix <= 2 || iy <= 2) continue;
      const iArea = ix * iy;
      const elArea = Math.max(1, r.width * r.height);
      if (elArea > vw * vh * 0.72) continue;
      const coverage = iArea / Math.min(elArea, bArea);
      const leafBoost = el.children.length === 0 ? 1.35 : (el.children.length <= 3 ? 1.1 : 0.8);
      cands.push({ el, score: coverage * leafBoost * (iArea / bArea + 0.25), elArea });
    }
    cands.sort((a, b) => b.score - a.score || a.elArea - b.elArea);
    const picked = [];
    const seen = new Set();
    for (const c of cands) {
      if (picked.length >= 5) break;
      const info = serializeEl(c.el, picked.length === 0);
      if (!info.selector || seen.has(info.selector)) continue;
      seen.add(info.selector);
      picked.push(info);
    }
    return picked;
  };

  let pins = [];
  let activePinId = '';
  let pinSeq = 0;
  let hoveredEl = null;
  let dragState = null;
  let passthrough = false;

  const setRectStyle = (el, r) => {
    el.style.left = Math.round(r.x) + 'px';
    el.style.top = Math.round(r.y) + 'px';
    el.style.width = Math.max(4, Math.round(r.width)) + 'px';
    el.style.height = Math.max(4, Math.round(r.height)) + 'px';
  };

  const hideHover = () => {
    hoveredEl = null;
    hoverBox.classList.remove('is-show');
    hoverTag.classList.remove('is-show');
  };

  const positionComposerFor = pin => {
    if (!pin) {
      composer.classList.remove('is-show');
      return;
    }
    composer.classList.add('is-show');
    const vw = window.innerWidth || 800;
    const vh = window.innerHeight || 600;
    const rc = composer.getBoundingClientRect();
    const cw = Math.min(vw - 20, Math.max(290, Math.round(rc.width || composer.offsetWidth || 350)));
    const ch = Math.round(rc.height || composer.offsetHeight || 42);
    const r = pin.rect;
    let left = r.x + r.width + 14;
    let top = r.y - 4;
    if (left + cw > vw - 12) {
      left = r.x;
      top = (r.y + r.height + 12 + ch <= vh - 12) ? (r.y + r.height + 12) : Math.max(58, r.y - ch - 12);
    }
    left = Math.max(10, Math.min(vw - cw - 10, left));
    top = Math.max(58, Math.min(vh - ch - 12, top));
    composer.style.left = Math.round(left) + 'px';
    composer.style.top = Math.round(top) + 'px';
  };

  const renderPins = () => {
    pinsLayer.textContent = '';
    pins.forEach((pin, idx) => {
      pin.num = idx + 1;
      const box = document.createElement('div');
      box.className = 'veeco-ann-pin-box' + (pin.id === activePinId ? ' is-active' : '');
      setRectStyle(box, pin.rect);
      const badge = document.createElement('button');
      badge.type = 'button';
      badge.className = 'veeco-ann-pin-badge';
      badge.textContent = String(pin.num);
      const bx = Math.max(4, Math.min((window.innerWidth || 800) - 28, pin.rect.x + pin.rect.width - 10));
      const by = Math.max(4, Math.min((window.innerHeight || 600) - 28, pin.rect.y - 12));
      badge.style.left = Math.round(bx) + 'px';
      badge.style.top = Math.round(by) + 'px';
      badge.title = pin.comment || ('点击编辑批注 #' + pin.num);
      badge.addEventListener('click', ev => {
        ev.stopPropagation();
        openComposer(pin.id);
      });
      pinsLayer.append(box, badge);
    });
    const savedCount = pins.filter(p => p.saved).length;
    batchBar.hidden = savedCount === 0;
    batchCount.textContent = '已标 ' + savedCount + ' 处';
    const active = pins.find(p => p.id === activePinId);
    if (active) positionComposerFor(active);
    else composer.classList.remove('is-show');
  };

  const openComposer = pinId => {
    activePinId = pinId;
    const pin = pins.find(p => p.id === pinId);
    if (!pin) return;
    hideHover();
    renderPins();
    input.value = pin.comment || '';
    setTimeout(() => { input.focus(); input.select(); }, 10);
  };

  const closeComposer = (dropIfEmptyDraft = false) => {
    if (dropIfEmptyDraft && activePinId) {
      const idx = pins.findIndex(p => p.id === activePinId);
      if (idx >= 0 && !pins[idx].saved && !String(input.value || '').trim()) {
        pins.splice(idx, 1);
      }
    }
    activePinId = '';
    composer.classList.remove('is-show');
    renderPins();
  };

  const commitActiveText = (markSaved = true) => {
    const pin = pins.find(p => p.id === activePinId);
    if (!pin) return null;
    pin.comment = String(input.value || '').trim();
    if (markSaved) pin.saved = true;
    return pin;
  };

  const submitAll = autoSend => {
    if (activePinId) commitActiveText(true);
    if (!pins.length) return;
    const payload = {
      type: 'submit',
      autoSend: Boolean(autoSend),
      page: getPageMeta(),
      annotations: pins.map((p, i) => ({
        num: i + 1,
        kind: p.kind,
        comment: p.comment || '',
        rect: p.rect,
        element: p.element || null,
        elements: p.elements || [],
      })),
    };
    activePinId = '';
    renderPins();
    root.classList.add('is-capturing');
    emit(payload);
  };

  const onBackdropDown = ev => {
    if (ev.button !== 0 || passthrough) return;
    ev.preventDefault();
    ev.stopPropagation();
    if (activePinId) {
      const cur = pins.find(p => p.id === activePinId);
      if (cur && String(input.value || '').trim()) {
        cur.comment = String(input.value || '').trim();
        cur.saved = true;
      } else if (cur && !cur.saved) {
        pins = pins.filter(p => p.id !== cur.id);
      }
      activePinId = '';
    }
    dragState = { startX: ev.clientX, startY: ev.clientY, curX: ev.clientX, curY: ev.clientY, dragging: false };
  };

  const onDocMove = ev => {
    if (passthrough) return;
    if (dragState) {
      dragState.curX = ev.clientX;
      dragState.curY = ev.clientY;
      const dx = Math.abs(dragState.curX - dragState.startX);
      const dy = Math.abs(dragState.curY - dragState.startY);
      if (dx > 8 || dy > 8) {
        dragState.dragging = true;
        hideHover();
        const x = Math.min(dragState.startX, dragState.curX);
        const y = Math.min(dragState.startY, dragState.curY);
        setRectStyle(dragBox, { x, y, width: dx, height: dy });
        dragBox.classList.add('is-show');
      }
      return;
    }
    if (activePinId) return;
    const el = elementAt(ev.clientX, ev.clientY);
    if (!el) { hideHover(); return; }
    hoveredEl = el;
    const r = el.getBoundingClientRect();
    if (r.width < 2 || r.height < 2) { hideHover(); return; }
    setRectStyle(hoverBox, { x: r.left, y: r.top, width: r.width, height: r.height });
    hoverBox.classList.add('is-show');
    const tag = (el.tagName || 'div').toLowerCase();
    const id = el.id ? '#' + el.id : '';
    const cls = cleanCls(el).slice(0, 2).map(c => '.' + c).join('');
    hoverTag.textContent = tag + id + cls + ' · ' + Math.round(r.width) + '×' + Math.round(r.height);
    hoverTag.style.left = Math.max(6, Math.min((window.innerWidth || 800) - 220, Math.round(r.left))) + 'px';
    hoverTag.style.top = Math.max(6, Math.round(r.top >= 28 ? r.top - 24 : r.bottom + 6)) + 'px';
    hoverTag.classList.add('is-show');
  };

  const onDocUp = ev => {
    if (!dragState) return;
    const ds = dragState;
    dragState = null;
    dragBox.classList.remove('is-show');
    if (ds.dragging) {
      const x = Math.min(ds.startX, ds.curX);
      const y = Math.min(ds.startY, ds.curY);
      const w = Math.abs(ds.curX - ds.startX);
      const h = Math.abs(ds.curY - ds.startY);
      const els = inspectRect(x, y, w, h);
      const pin = {
        id: 'pin-' + (++pinSeq),
        kind: 'area',
        rect: { x: Math.round(x), y: Math.round(y), width: Math.round(w), height: Math.round(h) },
        element: els[0] || null,
        elements: els,
        comment: '',
        saved: false,
      };
      pins.push(pin);
      openComposer(pin.id);
      return;
    }
    const el = elementAt(ev.clientX, ev.clientY);
    if (!el) return;
    const info = serializeEl(el, true);
    const pin = {
      id: 'pin-' + (++pinSeq),
      kind: 'element',
      rect: info.rect,
      element: info,
      elements: [info],
      comment: '',
      saved: false,
    };
    pins.push(pin);
    openComposer(pin.id);
  };

  const setPassthrough = on => {
    if (passthrough === on) return;
    passthrough = on;
    root.classList.toggle('is-passthrough', on);
    hint.classList.toggle('is-passthrough', on);
    backdrop.style.pointerEvents = on ? 'none' : 'auto';
    if (on) {
      hideHover();
      hintSpan1.textContent = '已临时穿透 · 可正常点击或滚动网页（松开';
      hintSpan2.textContent = '恢复批注）';
    } else {
      hintSpan1.textContent = '单击元素或拖拽框选区域 · 按住';
      hintSpan2.textContent = '临时操作网页';
    }
  };

  const onKeyDown = ev => {
    if (ev.key === 'Escape') {
      ev.preventDefault();
      ev.stopPropagation();
      if (activePinId) closeComposer(true);
      else emit({ type: 'exit' });
      return;
    }
    if (ev.code === 'Space' && document.activeElement !== input) {
      ev.preventDefault();
      ev.stopPropagation();
      setPassthrough(true);
    }
  };

  const onKeyUp = ev => {
    if (ev.code === 'Space' && passthrough) {
      ev.preventDefault();
      ev.stopPropagation();
      setPassthrough(false);
    }
  };

  input.addEventListener('keydown', ev => {
    if (ev.key === 'Enter' && (ev.metaKey || ev.ctrlKey)) {
      ev.preventDefault();
      commitActiveText(true);
      closeComposer(false);
      return;
    }
    if (ev.key === 'Enter' && !ev.shiftKey && !ev.isComposing) {
      ev.preventDefault();
      submitAll(true);
    }
  });
  pinBtn.addEventListener('click', ev => {
    ev.stopPropagation();
    commitActiveText(true);
    closeComposer(false);
  });
  attachBtn.addEventListener('click', ev => {
    ev.stopPropagation();
    submitAll(false);
  });
  sendBtn.addEventListener('click', ev => {
    ev.stopPropagation();
    submitAll(true);
  });
  delBtn.addEventListener('click', ev => {
    ev.stopPropagation();
    if (activePinId) pins = pins.filter(p => p.id !== activePinId);
    closeComposer(false);
  });
  batchAttachBtn.addEventListener('click', ev => { ev.stopPropagation(); submitAll(false); });
  batchSendBtn.addEventListener('click', ev => { ev.stopPropagation(); submitAll(true); });
  batchClearBtn.addEventListener('click', ev => {
    ev.stopPropagation();
    pins = [];
    closeComposer(false);
  });

  backdrop.addEventListener('mousedown', onBackdropDown, true);
  document.addEventListener('mousemove', onDocMove, true);
  document.addEventListener('mouseup', onDocUp, true);
  window.addEventListener('keydown', onKeyDown, true);
  window.addEventListener('keyup', onKeyUp, true);
  window.addEventListener('blur', () => setPassthrough(false));

  window.__veecoAnnDestroy = () => {
    backdrop.removeEventListener('mousedown', onBackdropDown, true);
    document.removeEventListener('mousemove', onDocMove, true);
    document.removeEventListener('mouseup', onDocUp, true);
    window.removeEventListener('keydown', onKeyDown, true);
    window.removeEventListener('keyup', onKeyUp, true);
    try { root.remove(); } catch {}
    try { delete window.__veecoAnnDestroy; } catch {}
  };
  emit({ type: 'ready' });
})();`;
}

function buildDestroyScript() {
  return `(() => { if (typeof window.__veecoAnnDestroy === 'function') { try { window.__veecoAnnDestroy(); } catch {} } const el = document.getElementById('veecoAnnRoot'); if (el) el.remove(); return true; })()`;
}

module.exports = {
  ANNOTATOR_CSS,
  buildAnnotatorScript,
  buildDestroyScript,
};
