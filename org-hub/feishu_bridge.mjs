/**
 * Feishu-First Lightweight Bridge for Veeco Federated Org Hub.
 *
 * Enables zero-install "Feishu Virtual Members" (Path B2):
 * - Renders a sanitized PeerInquiry into a concise Feishu Interactive Card 2.0
 *   with 1-click option buttons and a signed callback action token.
 * - Verifies incoming Feishu card callbacks (`card.action.trigger` / interactive)
 *   against the target member's `feishu_open_id` and callback verification token
 *   so forwarded cards cannot be spoofed by another user.
 * - Optional real OpenAPI push when `FEISHU_APP_ID` + `FEISHU_APP_SECRET` are set;
 *   supports injectable `transport` for deterministic offline testing.
 */

import crypto from 'node:crypto';
import { HubError } from './store.mjs';

export function buildFeishuInquiryCard({
  orgName,
  inquiryId,
  orgId,
  fromMemberName,
  sharedLineName,
  question,
  contextSummary = '',
  suggestedOptions = [],
  urgency = 'blocking',
  actionSecret = '',
}) {
  const urgencyLabel = urgency === 'blocking' ? '阻塞确认' : urgency === 'low' ? '低优参考' : '常规确认';
  const headerTemplate = urgency === 'blocking' ? 'orange' : 'wathet';

  const opts = Array.isArray(suggestedOptions) && suggestedOptions.length
    ? suggestedOptions.slice(0, 4)
    : [
        { label: '确认可行', detail: '' },
        { label: '暂缓 / 需进一步沟通', detail: '' },
      ];

  const signAction = (idx, label) => {
    if (!actionSecret) return '';
    return crypto
      .createHmac('sha256', actionSecret)
      .update(`${orgId}:${inquiryId}:${idx}:${label}`)
      .digest('hex')
      .slice(0, 32);
  };

  const buttons = opts.map((opt, idx) => {
    const label = typeof opt === 'string' ? opt : String(opt.label || `选项 ${idx + 1}`);
    return {
      tag: 'button',
      type: idx === 0 ? 'primary' : 'default',
      text: { tag: 'plain_text', content: label.slice(0, 40) },
      value: {
        veeco_action: 'peer_inquiry_answer',
        org_id: orgId,
        inquiry_id: inquiryId,
        option_index: idx,
        option_label: label.slice(0, 120),
        sig: signAction(idx, label.slice(0, 120)),
      },
    };
  });

  buttons.push({
    tag: 'button',
    type: 'danger',
    text: { tag: 'plain_text', content: '非我负责 / 拒答' },
    value: {
      veeco_action: 'peer_inquiry_reject',
      org_id: orgId,
      inquiry_id: inquiryId,
      reject_code: 'out_of_scope',
      sig: signAction(-1, 'reject'),
    },
  });

  const elements = [
    {
      tag: 'markdown',
      content: `**提问方**：${fromMemberName || '同事'} · ${sharedLineName || '共享线'}\n**问题**：${question}`,
    },
  ];
  if (contextSummary) {
    elements.push({
      tag: 'markdown',
      content: `**背景摘要**：${contextSummary.slice(0, 600)}`,
    });
  }
  elements.push({
    tag: 'action',
    actions: buttons,
  });
  elements.push({
    tag: 'note',
    elements: [
      {
        tag: 'plain_text',
        content: `Veeco Team · 点击按钮即自动回传结论并唤醒同事任务（ID: ${inquiryId.slice(0, 16)}）`,
      },
    ],
  });

  return {
    schema: '2.0',
    config: { wide_screen_mode: true },
    header: {
      template: headerTemplate,
      title: {
        tag: 'plain_text',
        content: `[${orgName || 'Veeco Team'}] ${urgencyLabel} · 同事 Agent 询问`,
      },
    },
    body: {
      elements,
    },
  };
}

export function buildFeishuDelegationCard({
  orgName,
  delegationId,
  orgId,
  fromMemberName,
  sharedLineName,
  title,
  brief = '',
  criteria = '',
  due = '',
  actionSecret = '',
}) {
  const signAction = (act) => {
    if (!actionSecret) return '';
    return crypto
      .createHmac('sha256', actionSecret)
      .update(`${orgId}:${delegationId}:deleg:${act}`)
      .digest('hex')
      .slice(0, 32);
  };

  const buttons = [
    {
      tag: 'button',
      type: 'primary',
      text: { tag: 'plain_text', content: '确认接单' },
      value: {
        veeco_action: 'delegation_accept',
        org_id: orgId,
        delegation_id: delegationId,
        sig: signAction('accept'),
      },
    },
    {
      tag: 'button',
      type: 'default',
      text: { tag: 'plain_text', content: '已完成并交付' },
      value: {
        veeco_action: 'delegation_complete',
        org_id: orgId,
        delegation_id: delegationId,
        sig: signAction('complete'),
      },
    },
    {
      tag: 'button',
      type: 'danger',
      text: { tag: 'plain_text', content: '暂无法承接 / 退回' },
      value: {
        veeco_action: 'delegation_reject',
        org_id: orgId,
        delegation_id: delegationId,
        sig: signAction('reject'),
      },
    },
  ];

  const metaBits = [
    `**发起人**：${fromMemberName || '同事'} · ${sharedLineName || '共享线'}`,
    `**委派事项**：${title || '协作任务'}`,
  ];
  if (due) metaBits.push(`**期望截止**：${due}`);
  const elements = [{ tag: 'markdown', content: metaBits.join('\n') }];
  if (brief && brief !== title) {
    elements.push({ tag: 'markdown', content: `**任务说明**：${brief.slice(0, 600)}` });
  }
  if (criteria) {
    elements.push({ tag: 'markdown', content: `**验收口径**：${criteria.slice(0, 400)}` });
  }
  elements.push({ tag: 'action', actions: buttons });
  elements.push({
    tag: 'note',
    elements: [
      {
        tag: 'plain_text',
        content: `Veeco Team · 确认接单或交付后将自动回传刷新同事目标进度树（ID: ${String(delegationId || '').slice(0, 16)}）`,
      },
    ],
  });

  return {
    schema: '2.0',
    config: { wide_screen_mode: true },
    header: {
      template: 'blue',
      title: {
        tag: 'plain_text',
        content: `[${orgName || 'Veeco Team'}] 跨人任务委派 · 待你确认接单`,
      },
    },
    body: { elements },
  };
}

export function buildFeishuDelegationResolvedCard({ title, statusLabel, detailText, actorName, template = 'green' }) {
  return {
    schema: '2.0',
    config: { wide_screen_mode: true },
    header: {
      template,
      title: {
        tag: 'plain_text',
        content: statusLabel || '已更新委派状态',
      },
    },
    body: {
      elements: [
        {
          tag: 'markdown',
          content: `**委派事项**：${title || ''}\n**处理结果**：${detailText || ''}\n**操作人**：${actorName || ''}`,
        },
      ],
    },
  };
}

export function buildFeishuNudgeCard({ orgName, delegationId, orgId, fromMemberName, title, message, actionSecret = '' }) {
  const signAction = (act) => {
    if (!actionSecret) return '';
    return crypto
      .createHmac('sha256', actionSecret)
      .update(`${orgId}:${delegationId}:deleg:${act}`)
      .digest('hex')
      .slice(0, 32);
  };
  return {
    schema: '2.0',
    config: { wide_screen_mode: true },
    header: {
      template: 'orange',
      title: {
        tag: 'plain_text',
        content: `[${orgName || 'Veeco Team'}] 进度提醒 · ${String(title || '').slice(0, 28)}`,
      },
    },
    body: {
      elements: [
        {
          tag: 'markdown',
          content: `**提醒人**：${fromMemberName || '同事'}\n**说明**：${String(message || '辛苦看下最新进展～').slice(0, 500)}`,
        },
        {
          tag: 'action',
          actions: [
            {
              tag: 'button',
              type: 'primary',
              text: { tag: 'plain_text', content: '已完成并交付' },
              value: {
                veeco_action: 'delegation_complete',
                org_id: orgId,
                delegation_id: delegationId,
                sig: signAction('complete'),
              },
            },
            {
              tag: 'button',
              type: 'default',
              text: { tag: 'plain_text', content: '确认推进中' },
              value: {
                veeco_action: 'delegation_accept',
                org_id: orgId,
                delegation_id: delegationId,
                sig: signAction('accept'),
              },
            },
          ],
        },
      ],
    },
  };
}

export function buildFeishuResolvedCard({ question, decisionText, actorName, rejected = false }) {
  return {
    schema: '2.0',
    config: { wide_screen_mode: true },
    header: {
      template: rejected ? 'grey' : 'green',
      title: {
        tag: 'plain_text',
        content: rejected ? '已退回同事任务' : '已拍板 · 已自动唤醒同事任务',
      },
    },
    body: {
      elements: [
        {
          tag: 'markdown',
          content: `**原问题**：${question || ''}\n**${rejected ? '处理说明' : '已确认结论'}**：${decisionText || ''}\n**确认人**：${actorName || ''}`,
        },
      ],
    },
  };
}

export class FeishuBridge {
  constructor({
    appId = '',
    appSecret = '',
    verificationToken = '',
    actionSecret = '',
    apiBase = 'https://open.feishu.cn/open-apis',
    transport = null,
  } = {}) {
    this.appId = String(appId || '').trim();
    this.appSecret = String(appSecret || '').trim();
    this.verificationToken = String(verificationToken || '').trim();
    this.actionSecret = String(actionSecret || this.appSecret || 'veeco-feishu-card-hmac').trim();
    this.apiBase = String(apiBase || 'https://open.feishu.cn/open-apis').replace(/\/+$/, '');
    this.transport = typeof transport === 'function' ? transport : null;
    this._tenantToken = '';
    this._tenantTokenExp = 0;
  }

  get enabled() {
    return Boolean(this.transport || (this.appId && this.appSecret));
  }

  async _getTenantAccessToken() {
    const now = Date.now();
    if (this._tenantToken && this._tenantTokenExp > now + 60_000) {
      return this._tenantToken;
    }
    const resp = await fetch(`${this.apiBase}/auth/v3/tenant_access_token/internal`, {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({ app_id: this.appId, app_secret: this.appSecret }),
    });
    const data = await resp.json();
    if (!resp.ok || data.code !== 0 || !data.tenant_access_token) {
      throw new Error(`Feishu token error: ${data.msg || resp.status}`);
    }
    this._tenantToken = data.tenant_access_token;
    this._tenantTokenExp = now + (Number(data.expire) || 7200) * 1000;
    return this._tenantToken;
  }

  async _deliverCard(openId, card) {
    if (!openId) {
      return { delivered: false, reason: 'missing_feishu_open_id' };
    }
    if (this.transport) {
      return await this.transport({
        receive_id: openId,
        receive_id_type: 'open_id',
        msg_type: 'interactive',
        card,
      });
    }
    if (!this.appId || !this.appSecret) {
      return { delivered: false, reason: 'feishu_not_configured', card };
    }
    const token = await this._getTenantAccessToken();
    const resp = await fetch(`${this.apiBase}/im/v1/messages?receive_id_type=open_id`, {
      method: 'POST',
      headers: {
        'Content-Type': 'application/json',
        Authorization: `Bearer ${token}`,
      },
      body: JSON.stringify({
        receive_id: openId,
        msg_type: 'interactive',
        content: JSON.stringify(card),
      }),
    });
    const data = await resp.json();
    return {
      delivered: resp.ok && data.code === 0,
      message_id: data?.data?.message_id || '',
      error: data.code === 0 ? '' : (data.msg || `http_${resp.status}`),
    };
  }

  async sendDelegationCard({ orgName, targetMember, delegationEnvelope }) {
    const openId = targetMember?.external_identity?.feishu_open_id || '';
    if (!openId) {
      return { delivered: false, reason: 'missing_feishu_open_id' };
    }
    const p = delegationEnvelope?.payload || {};
    const card = buildFeishuDelegationCard({
      orgName,
      delegationId: p.delegation_id,
      orgId: p.org_id,
      fromMemberName: p.from_member_name,
      sharedLineName: p.shared_line_name,
      title: p.title,
      brief: p.brief,
      criteria: p.criteria,
      due: p.due,
      actionSecret: this.actionSecret,
    });
    return await this._deliverCard(openId, card);
  }

  async sendNudgeCard({ orgName, targetMember, delegation, fromMemberName, message }) {
    const openId = targetMember?.external_identity?.feishu_open_id || '';
    if (!openId) {
      return { delivered: false, reason: 'missing_feishu_open_id' };
    }
    const card = buildFeishuNudgeCard({
      orgName,
      delegationId: delegation?.id,
      orgId: delegation?.org_id,
      fromMemberName,
      title: delegation?.title,
      message,
      actionSecret: this.actionSecret,
    });
    return await this._deliverCard(openId, card);
  }

  async sendInquiryCard({ orgName, targetMember, inquiryEnvelope }) {
    const openId = targetMember?.external_identity?.feishu_open_id || '';
    if (!openId) {
      return { delivered: false, reason: 'missing_feishu_open_id' };
    }
    const p = inquiryEnvelope?.payload || {};
    const card = buildFeishuInquiryCard({
      orgName,
      inquiryId: p.inquiry_id,
      orgId: p.org_id,
      fromMemberName: p.from_member_name,
      sharedLineName: p.shared_line_name,
      question: p.question,
      contextSummary: p.context_summary,
      suggestedOptions: p.suggested_options,
      urgency: p.urgency,
      actionSecret: this.actionSecret,
    });

    if (this.transport) {
      return await this.transport({
        receive_id: openId,
        receive_id_type: 'open_id',
        msg_type: 'interactive',
        card,
      });
    }
    if (!this.appId || !this.appSecret) {
      return { delivered: false, reason: 'feishu_not_configured', card };
    }
    const token = await this._getTenantAccessToken();
    const resp = await fetch(`${this.apiBase}/im/v1/messages?receive_id_type=open_id`, {
      method: 'POST',
      headers: {
        'Content-Type': 'application/json',
        Authorization: `Bearer ${token}`,
      },
      body: JSON.stringify({
        receive_id: openId,
        msg_type: 'interactive',
        content: JSON.stringify(card),
      }),
    });
    const data = await resp.json();
    return {
      delivered: resp.ok && data.code === 0,
      message_id: data?.data?.message_id || '',
      error: data.code === 0 ? '' : (data.msg || `http_${resp.status}`),
    };
  }

  parseCardCallback(body, { skipVerificationToken = false } = {}) {
    if (!body || typeof body !== 'object') {
      throw new HubError('无效的飞书回调报文', { status: 400, code: 'INVALID_FEISHU_CALLBACK' });
    }
    // URL verification handshake
    if (body.type === 'url_verification' && body.challenge) {
      if (!skipVerificationToken && this.verificationToken && body.token !== this.verificationToken) {
        throw new HubError('飞书回调验证令牌不匹配', { status: 401, code: 'INVALID_FEISHU_TOKEN' });
      }
      return { kind: 'challenge', challenge: String(body.challenge) };
    }
    const headerToken = body.header?.token || body.token || '';
    if (!skipVerificationToken && this.verificationToken && headerToken !== this.verificationToken) {
      throw new HubError('飞书回调令牌校验失败', { status: 401, code: 'INVALID_FEISHU_TOKEN' });
    }

    // Support both Card 2.0 (`event.action` + `event.operator.open_id`) and legacy interactive callback
    const ev = body.event && typeof body.event === 'object' ? body.event : body;
    const openId = String(ev.operator?.open_id || ev.open_id || body.open_id || '').trim();
    const actionVal = ev.action?.value || {};
    const formVal = ev.action?.form_value || {};
    const veecoAction = String(actionVal.veeco_action || '').trim();
    const orgId = String(actionVal.org_id || '').trim();
    const noteText = String(formVal.note || formVal.reply_note || actionVal.note || '').trim();

    if (veecoAction.startsWith('delegation_')) {
      const delegationId = String(actionVal.delegation_id || '').trim();
      const delegAct = veecoAction.slice('delegation_'.length);
      if (!openId || !delegationId || !orgId || !['accept', 'complete', 'reject'].includes(delegAct)) {
        throw new HubError('飞书委派卡片回调缺少必要字段', { status: 400, code: 'INCOMPLETE_FEISHU_CALLBACK' });
      }
      const expectedDelegSig = crypto
        .createHmac('sha256', this.actionSecret)
        .update(`${orgId}:${delegationId}:deleg:${delegAct}`)
        .digest('hex')
        .slice(0, 32);
      if (actionVal.sig && actionVal.sig !== expectedDelegSig) {
        throw new HubError('飞书卡片动作签名无效', { status: 403, code: 'INVALID_CARD_SIGNATURE' });
      }
      return {
        kind: 'delegation_respond',
        org_id: orgId,
        delegation_id: delegationId,
        open_id: openId,
        action: delegAct,
        delivery_summary: delegAct === 'complete' ? (noteText || '已在飞书卡片确认完成并交付') : '',
        reason: delegAct === 'reject' ? (noteText || '受托方在飞书卡片中退回了该委派') : '',
      };
    }

    const inquiryId = String(actionVal.inquiry_id || '').trim();
    if (!openId || !inquiryId || !orgId || !veecoAction) {
      throw new HubError('飞书卡片回调缺少必要字段', { status: 400, code: 'INCOMPLETE_FEISHU_CALLBACK' });
    }

    // Verify HMAC action sig when present or actionSecret configured
    const expectedSig = crypto
      .createHmac('sha256', this.actionSecret)
      .update(
        veecoAction === 'peer_inquiry_reject'
          ? `${orgId}:${inquiryId}:-1:reject`
          : `${orgId}:${inquiryId}:${Number(actionVal.option_index)}:${String(actionVal.option_label || '')}`,
      )
      .digest('hex')
      .slice(0, 32);
    if (actionVal.sig && actionVal.sig !== expectedSig) {
      throw new HubError('飞书卡片动作签名无效', { status: 403, code: 'INVALID_CARD_SIGNATURE' });
    }

    if (veecoAction === 'peer_inquiry_reject') {
      return {
        kind: 'respond',
        org_id: orgId,
        inquiry_id: inquiryId,
        open_id: openId,
        action: 'reject',
        reject_code: String(actionVal.reject_code || 'out_of_scope'),
        reason_text: noteText || '同事在飞书卡片中退回了该询问',
      };
    }

    const optLabel = String(actionVal.option_label || '').trim();
    const answerText = noteText ? `${optLabel}${optLabel ? '；' : ''}${noteText}` : optLabel;
    return {
      kind: 'respond',
      org_id: orgId,
      inquiry_id: inquiryId,
      open_id: openId,
      action: 'answer',
      selected_option_index:
        actionVal.option_index !== undefined && actionVal.option_index !== null ? Number(actionVal.option_index) : null,
      selected_option_label: optLabel,
      answer_text: answerText || '已确认',
    };
  }
}
