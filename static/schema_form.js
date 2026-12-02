/* Reusable Schema-Driven Form Renderer (CSP-strict, zero bare <select>, richPicker + #apPopover native) */
'use strict';

const SchemaForm = (() => {
  const CRON_PRESETS = [
    { label: '工作日 09:00', value: '0 9 * * 1-5' },
    { label: '每天 09:00', value: '0 9 * * *' },
    { label: '每周一 10:00', value: '0 10 * * 1' },
    { label: '每 4 小时', value: '0 */4 * * *' },
  ];

  function evalShowWhen(cond, values) {
    if (!cond || typeof cond !== 'object') return true;
    const cur = values ? values[cond.key] : undefined;
    if ('eq' in cond && cur !== cond.eq) return false;
    if ('neq' in cond && cur === cond.neq) return false;
    if (Array.isArray(cond.in) && !cond.in.includes(cur)) return false;
    if (Array.isArray(cond.not_in) && cond.not_in.includes(cur)) return false;
    return true;
  }

  function _fieldId(prefix, key) {
    return `${prefix}_${String(key || '').replace(/[^a-zA-Z0-9_-]/g, '_')}`;
  }

  function _renderUpstreamChips(ctx, targetInputId) {
    const vars = Array.isArray(ctx?.upstreamVars) ? ctx.upstreamVars : [];
    const items = [
      { token: '{{prev}}', label: '上一节点输出' },
      { token: '{{input}}', label: '初始输入' },
      ...vars.slice(0, 6),
    ];
    return `<div class="sf-var-bar" aria-label="插入上游变量">
      <span class="sf-var-lbl">变量</span>
      ${items.map(v => `<button type="button" class="sf-var-chip" data-sf-insert-target="${esc(targetInputId)}" data-sf-insert-token="${esc(v.token)}" title="${esc(v.token)}">${esc(v.label)}</button>`).join('')}
    </div>`;
  }

  function renderField(spec, values, ctx = {}) {
    if (!spec || !spec.key) return '';
    if (!evalShowWhen(spec.show_when, values)) return '';
    const prefix = ctx.prefix || 'sf';
    const fid = _fieldId(prefix, spec.key);
    const val = values && spec.key in values ? values[spec.key] : spec.default;
    const ftype = String(spec.type || 'text').toLowerCase();
    const hintHtml = spec.hint ? `<small class="sf-hint">${esc(spec.hint)}</small>` : '';
    const reqMark = spec.required ? '<span class="sf-req" aria-hidden="true">*</span>' : '';

    if (ftype === 'toggle') {
      const checked = Boolean(val);
      return `<div class="sf-field sf-field-row" data-sf-field="${esc(spec.key)}">
        <div class="sf-field-copy">
          <label class="sf-label" for="${esc(fid)}">${esc(spec.label || spec.key)}</label>
          ${hintHtml}
        </div>
        <button type="button" id="${esc(fid)}" role="switch" aria-checked="${checked ? 'true' : 'false'}" class="ap-switch ${checked ? 'is-on' : ''}" data-sf-toggle="${esc(spec.key)}" aria-label="${esc(spec.label || spec.key)}"><span class="ap-switch-thumb" aria-hidden="true"></span></button>
      </div>`;
    }

    if (ftype === 'select') {
      const opts = (Array.isArray(spec.options) ? spec.options : []).map(o => ({
        value: String(o.value ?? ''),
        label: String(o.label ?? o.value ?? ''),
        shortLabel: String(o.shortLabel || o.label || o.value || ''),
        desc: String(o.desc || ''),
        selected: String(val ?? '') === String(o.value ?? ''),
      }));
      const pickerHtml = typeof richPicker === 'function'
        ? richPicker({
            id: fid,
            name: spec.key,
            title: spec.label || spec.key,
            ariaLabel: spec.label || spec.key,
            layout: 'compact',
            extraClass: 'is-block select-pill-form sf-picker',
            btnClass: 'ap-form-picker-btn',
            options: opts,
          })
        : '';
      return `<div class="sf-field" data-sf-field="${esc(spec.key)}" data-sf-type="select">
        <label class="sf-label">${esc(spec.label || spec.key)}${reqMark}</label>
        ${pickerHtml}
        ${hintHtml}
      </div>`;
    }

    if (ftype === 'node_ref') {
      const nodes = Array.isArray(ctx.nodes) ? ctx.nodes : [];
      const curNodeId = String(ctx.currentNodeId || '');
      const opts = [
        { value: '', label: '不指定（默认顺序继续）', shortLabel: '不指定', selected: !val },
        ...nodes
          .filter(n => n && n.id !== curNodeId)
          .map(n => ({
            value: n.id,
            label: `${n.title} (${n.id})`,
            shortLabel: n.title,
            selected: String(val || '') === String(n.id),
          })),
      ];
      const pickerHtml = typeof richPicker === 'function'
        ? richPicker({
            id: fid,
            name: spec.key,
            title: spec.label || spec.key,
            ariaLabel: spec.label || spec.key,
            layout: 'compact',
            extraClass: 'is-block select-pill-form sf-picker',
            btnClass: 'ap-form-picker-btn',
            options: opts,
          })
        : '';
      return `<div class="sf-field" data-sf-field="${esc(spec.key)}" data-sf-type="node_ref">
        <label class="sf-label">${esc(spec.label || spec.key)}${reqMark}</label>
        ${pickerHtml}
        ${hintHtml}
      </div>`;
    }

    if (ftype === 'engine') {
      const aid = String(val || 'auto').trim().toLowerCase() || 'auto';
      const pickerHtml = typeof renderExecCascadePicker === 'function'
        ? renderExecCascadePicker({
            id: fid,
            name: spec.key,
            scope: ctx.engineScope || 'my-workflow-node',
            routingSlot: `${ctx.currentNodeId || 'node'}:${spec.key}`,
            agentId: aid,
            modelParams: {},
            includeAuto: true,
            allowOfflineCli: true,
            title: spec.label || '执行引擎 / 调度模式',
            ariaLabel: spec.label || '执行引擎 / 调度模式',
            align: 'right',
            extraClass: 'is-block select-pill-form sf-engine-picker',
            btnClass: 'ap-form-picker-btn',
          })
        : '';
      return `<div class="sf-field" data-sf-field="${esc(spec.key)}" data-sf-type="engine">
        <label class="sf-label">${esc(spec.label || spec.key)}${reqMark}</label>
        ${pickerHtml}
        ${hintHtml}
      </div>`;
    }

    if (ftype === 'cron') {
      const curStr = String(val ?? spec.default ?? '');
      return `<div class="sf-field" data-sf-field="${esc(spec.key)}" data-sf-type="cron">
        <label class="sf-label" for="${esc(fid)}">${esc(spec.label || spec.key)}${reqMark}</label>
        <input id="${esc(fid)}" type="text" class="sf-input sf-mono" data-sf-key="${esc(spec.key)}" value="${esc(curStr)}" placeholder="${esc(spec.placeholder || '0 9 * * 1-5')}" autocomplete="off">
        <div class="sf-chip-row">
          ${CRON_PRESETS.map(p => `<button type="button" class="sf-mini-chip ${curStr === p.value ? 'is-active' : ''}" data-sf-set-val="${esc(spec.key)}" data-sf-val="${esc(p.value)}">${esc(p.label)}</button>`).join('')}
        </div>
        ${hintHtml}
      </div>`;
    }

    if (ftype === 'tags') {
      const list = Array.isArray(val) ? val : [];
      return `<div class="sf-field" data-sf-field="${esc(spec.key)}" data-sf-type="tags">
        <label class="sf-label" for="${esc(fid)}">${esc(spec.label || spec.key)}${reqMark}</label>
        <div class="sf-tags-wrap">
          ${list.map(t => `<span class="sf-tag-pill"><span>${esc(t)}</span><button type="button" class="sf-tag-rm" data-sf-rm-tag="${esc(spec.key)}" data-sf-tag-val="${esc(t)}" aria-label="移除 ${esc(t)}">×</button></span>`).join('')}
          <input id="${esc(fid)}" type="text" class="sf-tag-input" data-sf-tag-add="${esc(spec.key)}" placeholder="${esc(spec.placeholder || '输入后回车添加')}" autocomplete="off">
        </div>
        ${hintHtml}
      </div>`;
    }

    if (ftype === 'prompt' || ftype === 'code' || ftype === 'textarea') {
      const rows = Math.max(2, Math.min(12, Number(spec.rows || (ftype === 'code' ? 6 : 4))));
      const cls = ftype === 'code' ? 'sf-textarea sf-mono' : 'sf-textarea';
      return `<div class="sf-field" data-sf-field="${esc(spec.key)}" data-sf-type="${esc(ftype)}">
        <div class="sf-label-row">
          <label class="sf-label" for="${esc(fid)}">${esc(spec.label || spec.key)}${reqMark}</label>
          ${ftype === 'code' && spec.lang ? `<span class="chip sf-lang-chip">${esc(spec.lang)}</span>` : ''}
        </div>
        <textarea id="${esc(fid)}" rows="${rows}" class="${cls}" data-sf-key="${esc(spec.key)}" placeholder="${esc(spec.placeholder || '')}">${esc(String(val ?? ''))}</textarea>
        ${ftype === 'prompt' ? _renderUpstreamChips(ctx, fid) : ''}
        ${hintHtml}
      </div>`;
    }

    if (ftype === 'number') {
      const minAttr = spec.min !== undefined ? ` min="${esc(String(spec.min))}"` : '';
      const maxAttr = spec.max !== undefined ? ` max="${esc(String(spec.max))}"` : '';
      return `<div class="sf-field" data-sf-field="${esc(spec.key)}" data-sf-type="number">
        <label class="sf-label" for="${esc(fid)}">${esc(spec.label || spec.key)}${reqMark}</label>
        <input id="${esc(fid)}" type="number" class="sf-input" data-sf-key="${esc(spec.key)}" data-sf-num="1" value="${esc(String(val ?? spec.default ?? ''))}"${minAttr}${maxAttr}>
        ${hintHtml}
      </div>`;
    }

    return `<div class="sf-field" data-sf-field="${esc(spec.key)}" data-sf-type="text">
      <label class="sf-label" for="${esc(fid)}">${esc(spec.label || spec.key)}${reqMark}</label>
      <input id="${esc(fid)}" type="text" class="sf-input" data-sf-key="${esc(spec.key)}" value="${esc(String(val ?? ''))}" placeholder="${esc(spec.placeholder || '')}" autocomplete="off">
      ${hintHtml}
    </div>`;
  }

  function render(schema, values, ctx = {}) {
    const fields = Array.isArray(schema) ? schema : [];
    const html = fields.map(f => renderField(f, values || {}, ctx)).filter(Boolean).join('');
    return `<div class="sf-form" data-sf-prefix="${esc(ctx.prefix || 'sf')}">${html || '<div class="hint">此节点无需额外配置</div>'}</div>`;
  }

  function summarize(spec, config, opts = {}) {
    if (!spec || !config) return [];
    const fields = Array.isArray(spec.summary_fields) ? spec.summary_fields : [];
    const out = [];
    for (const k of fields) {
      const raw = config[k];
      if (raw === undefined || raw === null || raw === '') continue;
      if (k === 'engine') {
        const lbl = typeof opts.formatEngine === 'function' ? opts.formatEngine(String(raw)) : String(raw);
        out.push({ key: k, text: lbl });
      } else {
        const txt = Array.isArray(raw) ? raw.join(', ') : String(raw).replace(/\s+/g, ' ').trim();
        if (txt) out.push({ key: k, text: txt.length > 52 ? txt.slice(0, 51) + '…' : txt });
      }
    }
    return out.slice(0, 2);
  }

  function bind(containerEl, { onChange, onStructuralChange } = {}) {
    if (!containerEl || containerEl.dataset.sfBound === '1') return;
    containerEl.dataset.sfBound = '1';

    containerEl.addEventListener('input', e => {
      const el = e.target;
      if (!el) return;
      if (el.dataset?.sfKey) {
        const key = el.dataset.sfKey;
        const val = el.dataset.sfNum === '1' ? Number(el.value || 0) : el.value;
        if (typeof onChange === 'function') onChange(key, val, false);
      }
    });

    containerEl.addEventListener('change', e => {
      const el = e.target;
      if (!el) return;
      const fieldWrap = el.closest('[data-sf-field]');
      if (!fieldWrap) return;
      const ftype = fieldWrap.dataset.sfType || '';
      const key = fieldWrap.dataset.sfField || el.name || '';
      if (!key) return;
      if (ftype === 'select' || ftype === 'node_ref') {
        if (typeof onStructuralChange === 'function') onStructuralChange(key, el.value);
        else if (typeof onChange === 'function') onChange(key, el.value, true);
      }
    });

    containerEl.addEventListener('keydown', e => {
      const el = e.target;
      if (el?.dataset?.sfTagAdd && e.key === 'Enter') {
        e.preventDefault();
        const key = el.dataset.sfTagAdd;
        const nextTag = String(el.value || '').trim();
        if (!nextTag) return;
        el.value = '';
        if (typeof onStructuralChange === 'function') onStructuralChange(key, { __tagAdd: nextTag });
      }
    });

    containerEl.addEventListener('click', e => {
      const tog = e.target.closest('[data-sf-toggle]');
      if (tog) {
        const key = tog.dataset.sfToggle;
        const nextVal = tog.getAttribute('aria-checked') !== 'true';
        if (typeof onStructuralChange === 'function') onStructuralChange(key, nextVal);
        return;
      }
      const setBtn = e.target.closest('[data-sf-set-val]');
      if (setBtn) {
        const key = setBtn.dataset.sfSetVal;
        const val = setBtn.dataset.sfVal || '';
        if (typeof onStructuralChange === 'function') onStructuralChange(key, val);
        return;
      }
      const rmBtn = e.target.closest('[data-sf-rm-tag]');
      if (rmBtn) {
        const key = rmBtn.dataset.sfRmTag;
        const val = rmBtn.dataset.sfTagVal || '';
        if (typeof onStructuralChange === 'function') onStructuralChange(key, { __tagRemove: val });
        return;
      }
      const insBtn = e.target.closest('[data-sf-insert-target]');
      if (insBtn) {
        const target = document.getElementById(insBtn.dataset.sfInsertTarget);
        const token = insBtn.dataset.sfInsertToken || '';
        if (target && token) {
          const start = target.selectionStart ?? target.value.length;
          const end = target.selectionEnd ?? target.value.length;
          target.value = target.value.slice(0, start) + token + target.value.slice(end);
          target.focus();
          target.setSelectionRange(start + token.length, start + token.length);
          target.dispatchEvent(new Event('input', { bubbles: true }));
        }
      }
    });
  }

  return { renderField, render, evalShowWhen, summarize, bind, CRON_PRESETS };
})();

if (typeof window !== 'undefined') window.SchemaForm = SchemaForm;
