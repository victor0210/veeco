'use strict';

const SAFE_EXTERNAL_PROTOCOLS = new Set(['http:', 'https:', 'mailto:']);
const SAFE_EMBEDDED_PROTOCOLS = new Set(['http:', 'https:']);

function parseUrlSafe(rawUrl) {
  const s = String(rawUrl || '').trim();
  if (!s) return null;
  try {
    return new URL(s);
  } catch {
    return null;
  }
}

function isSafeExternalUrl(rawUrl) {
  const u = parseUrlSafe(rawUrl);
  return Boolean(u && SAFE_EXTERNAL_PROTOCOLS.has(u.protocol));
}

function isSafeEmbeddedBrowserUrl(rawUrl) {
  const u = parseUrlSafe(rawUrl);
  return Boolean(u && SAFE_EMBEDDED_PROTOCOLS.has(u.protocol));
}

function _isSameWorkbenchOrigin(u, veecoBase) {
  if (!u || !SAFE_EMBEDDED_PROTOCOLS.has(u.protocol)) return false;
  const base = parseUrlSafe(veecoBase || 'http://127.0.0.1:8765');
  if (!base) return false;
  const targetPort = u.port || (u.protocol === 'https:' ? '443' : '80');
  const basePort = base.port || (base.protocol === 'https:' ? '443' : '80');
  if (targetPort !== basePort) return false;
  const targetHost = u.hostname.toLowerCase();
  const baseHost = base.hostname.toLowerCase();
  if (targetHost === baseHost) return true;
  const localHosts = new Set(['127.0.0.1', 'localhost']);
  return localHosts.has(targetHost) && localHosts.has(baseHost);
}

function isMainWorkbenchUrl(rawUrl, veecoBase) {
  const u = parseUrlSafe(rawUrl);
  if (!_isSameWorkbenchOrigin(u, veecoBase)) return false;
  const p = u.pathname || '/';
  return p === '' || p === '/' || p === '/index.html';
}

function isWorkbenchDownloadUrl(rawUrl, veecoBase) {
  const u = parseUrlSafe(rawUrl);
  if (!_isSameWorkbenchOrigin(u, veecoBase)) return false;
  return u.searchParams.get('download') === '1';
}

function classifyMainWindowOpen(rawUrl, veecoBase) {
  if (isMainWorkbenchUrl(rawUrl, veecoBase)) return 'workbench';
  if (isWorkbenchDownloadUrl(rawUrl, veecoBase)) return 'download';
  if (isSafeEmbeddedBrowserUrl(rawUrl)) return 'embedded';
  if (isSafeExternalUrl(rawUrl)) return 'external';
  return 'deny';
}

function classifyMainWindowNavigation(rawUrl, veecoBase) {
  if (isMainWorkbenchUrl(rawUrl, veecoBase)) return 'allow';
  if (isWorkbenchDownloadUrl(rawUrl, veecoBase)) return 'allow';
  if (isSafeEmbeddedBrowserUrl(rawUrl)) return 'embedded';
  if (isSafeExternalUrl(rawUrl)) return 'external';
  return 'deny';
}

function buildMainContextMenuSpec(params = {}, veecoBase = 'http://127.0.0.1:8765') {
  const items = [];
  const linkURL = String(params?.linkURL || '').trim();
  const hasSafeLink = isSafeExternalUrl(linkURL);
  if (hasSafeLink) {
    if (
      isSafeEmbeddedBrowserUrl(linkURL)
      && !isMainWorkbenchUrl(linkURL, veecoBase)
      && !isWorkbenchDownloadUrl(linkURL, veecoBase)
    ) {
      items.push({
        id: 'open-embedded',
        label: '在右侧内置浏览器打开',
        url: linkURL,
      });
    }
    items.push({
      id: 'open-external',
      label: '在系统默认浏览器打开',
      url: linkURL,
    });
    items.push({
      id: 'copy-link',
      label: '复制链接地址',
      url: linkURL,
    });
  }

  const selectionText = String(params?.selectionText || '').trim();
  const isEditable = Boolean(params?.isEditable);
  const editFlags = params?.editFlags && typeof params.editFlags === 'object' ? params.editFlags : {};

  if (isEditable || selectionText) {
    if (items.length > 0) items.push({ type: 'separator' });
    if (isEditable) {
      if (selectionText) {
        items.push({ role: 'cut', label: '剪切', enabled: editFlags.canCut !== false });
        items.push({ role: 'copy', label: '复制', enabled: editFlags.canCopy !== false });
      }
      items.push({ role: 'paste', label: '粘贴', enabled: editFlags.canPaste !== false });
      items.push({ role: 'selectAll', label: '全选', enabled: editFlags.canSelectAll !== false });
    } else if (selectionText) {
      items.push({ role: 'copy', label: '复制', enabled: editFlags.canCopy !== false });
    }
  }

  return items;
}

module.exports = {
  parseUrlSafe,
  isSafeExternalUrl,
  isSafeEmbeddedBrowserUrl,
  isMainWorkbenchUrl,
  isWorkbenchDownloadUrl,
  classifyMainWindowOpen,
  classifyMainWindowNavigation,
  buildMainContextMenuSpec,
};
