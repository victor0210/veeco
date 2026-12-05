#!/usr/bin/env python3
"""Render studio-grade README hero graphics & OG share card using Veeco's real sprites & vendor SVGs."""
from __future__ import annotations

import base64
import json
from pathlib import Path

from PIL import Image
from playwright.sync_api import sync_playwright

ROOT = Path(__file__).resolve().parent.parent


def _data_uri_png(path: Path) -> str:
    raw = path.read_bytes()
    return "data:image/png;base64," + base64.b64encode(raw).decode("ascii")


def _inline_svg(path: Path) -> str:
    return path.read_text(encoding="utf-8").strip()


COPY = {
    "en": {
        "tagline": "Living Pixel Office  ·  macOS Notch Pet  ·  Multi-Agent Workbench",
        "meta_pill": "v0.1.0  ·  MIT  ·  Local-First",
        "win_title": "Veeco  —  Pixel Office",
        "win_pool": "Chrome 9301",
        "win_update": "↑ v0.1.0",
        "notch_running": "3 active",
        "ceo_label": "CEO SUITE",
        "cafe_label": "CAFE",
        "gym_label": "LOUNGE & GYM",
        "dock_prompt": "Run 7-stage verification across Codex, Claude & Antigravity…",
        "dock_btn": "Confirm & Dispatch",
        "desks": [
            {"seat": "#1", "agent": "codex", "shirt": "#3B82F6", "status": "done", "label": "Codex · Ready", "badge": "146/146 ✓"},
            {"seat": "#2", "agent": "antigravity", "shirt": "#0EA5E9", "status": "blocked", "label": "Agy · 9301", "badge": "Takeover"},
            {"seat": "#3", "agent": "claude", "shirt": "#F59E0B", "status": "running", "label": "Claude · Lock", "badge": "Stage 5/7"},
            {"seat": "#4", "agent": "gemini", "shirt": "#14B8A6", "status": "running", "label": "Gemini · Docs", "badge": "Syncing"},
            {"seat": "#5", "agent": "deepseek", "shirt": "#6366F1", "status": "coffee", "label": "DeepSeek · Idle", "badge": "Standby"},
            {"seat": "#6", "agent": "qwen", "shirt": "#8B5CF6", "status": "running", "label": "Qwen · Eval", "badge": "Checking"},
        ],
        "phone_hdr": "Veeco Mobile",
        "phone_net": "Tailscale Private",
        "takeover_tag": "CHROME SLOT 9301 · ISOLATED",
        "takeover_title": "2FA Gate Detected",
        "takeover_sub": "2x live interactive stream ready — personal Chrome untouched",
        "takeover_btn": "Take Over & Resume",
        "gate_kicker": "HUMAN BUTTON GATE",
        "gate_title": "Publish Release v0.1.0",
        "gate_meta": "Engineering  ·  7/7 checks passed",
        "gate_btn": "Confirm & Run",
        "feed_kicker": "LIVE FEED",
        "feed_rows": [
            ("ok", "✓ Codex · 146/146 tests passed · 2m"),
            ("info", "↑ Veeco v0.1.0 · Fast mirror verified"),
        ],
        "phone_tabs": ["Tasks", "Office", "Chat", "Settings"],
        "caps": [
            ("Isolated Chrome Pool", "Dedicated 9301–9304 slots"),
            ("Lossless Handoff", "Switch CLIs & APIs mid-run"),
            ("30+ DIY Pixel Skins", "16×16 image decor studio"),
            ("Fast Mirror Updater", "SHA-256 verified installers"),
        ],
    },
    "zh": {
        "tagline": "活的像素办公室  ·  macOS 刘海屏桌宠  ·  多 Agent 调度工作台",
        "meta_pill": "v0.1.0  ·  MIT  ·  本地优先",
        "win_title": "Veeco  —  像素办公室",
        "win_pool": "Chrome 9301",
        "win_update": "↑ v0.1.0",
        "notch_running": "3 运行中",
        "ceo_label": "CEO 行政套房",
        "cafe_label": "咖啡角",
        "gym_label": "休息与健身区",
        "dock_prompt": "调度 Codex、Claude 与 Antigravity 执行 7 环验证流水线…",
        "dock_btn": "确认并派工",
        "desks": [
            {"seat": "#1", "agent": "codex", "shirt": "#3B82F6", "status": "done", "label": "Codex · 已完成", "badge": "146/146 ✓"},
            {"seat": "#2", "agent": "antigravity", "shirt": "#0EA5E9", "status": "blocked", "label": "Agy · 9301", "badge": "待接管"},
            {"seat": "#3", "agent": "claude", "shirt": "#F59E0B", "status": "running", "label": "Claude · 并发锁", "badge": "第 5/7 环"},
            {"seat": "#4", "agent": "gemini", "shirt": "#14B8A6", "status": "running", "label": "Gemini · 文档", "badge": "同步中"},
            {"seat": "#5", "agent": "deepseek", "shirt": "#6366F1", "status": "coffee", "label": "DeepSeek · 待命", "badge": "咖啡区"},
            {"seat": "#6", "agent": "qwen", "shirt": "#8B5CF6", "status": "running", "label": "Qwen · 评测", "badge": "复核中"},
        ],
        "phone_hdr": "Veeco 移动伴侣",
        "phone_net": "Tailscale 私网直连",
        "takeover_tag": "隔离 CHROME 9301 · 已停靠",
        "takeover_title": "遇到登录验证弹窗",
        "takeover_sub": "2x 实时交互投屏已就绪，绝不触碰个人日常浏览器",
        "takeover_btn": "实时接管并交回",
        "gate_kicker": "人工按钮拍板门禁",
        "gate_title": "发布 Veeco v0.1.0",
        "gate_meta": "核心研发线  ·  7/7 项校验已通过",
        "gate_btn": "确认并派工",
        "feed_kicker": "实时动态",
        "feed_rows": [
            ("ok", "✓ Codex · 146/146 单测通过 · 2 分钟前"),
            ("info", "↑ Veeco v0.1.0 · 高速镜像已校验"),
        ],
        "phone_tabs": ["待办", "办公室", "对话", "设置"],
        "caps": [
            ("专属隔离浏览器池", "9301–9304 槽位强隔离"),
            ("跨引擎无损交接", "CLI 与大模型随时接力"),
            ("30+ DIY 像素皮肤", "上传图片转 16×16 摆件"),
            ("高速镜像更新链路", "多节点测速 + SHA-256 校验"),
        ],
    },
}


def build_html(lang: str) -> str:
    copy = COPY[lang]
    sprites_js = (ROOT / "static" / "sprites.js").read_text(encoding="utf-8")
    icon_uri = _data_uri_png(ROOT / "static" / "icon-512.png")
    vendor_names = ("openai", "claudecode", "antigravity", "geminicli", "deepseek", "ollama")
    vendor_svgs = "".join(
        f'<span class="vendor-chip">{_inline_svg(ROOT / "static" / "icons" / "vendors" / f"{v}.svg")}</span>'
        for v in vendor_names
    )
    phone_tabs_html = "".join(
        f'<span class="phone-tab {"is-on" if idx == 0 else ""}">{lbl}</span>'
        for idx, lbl in enumerate(copy["phone_tabs"])
    )
    feed_rows_html = "".join(
        f'<div class="feed-row is-{kind}"><span>{text}</span></div>'
        for kind, text in copy["feed_rows"]
    )

    return f"""<!doctype html>
<html lang="{lang}">
<head>
<meta charset="utf-8" />
<style>
  * {{ box-sizing: border-box; }}
  html, body {{
    margin: 0;
    padding: 0;
    width: 1440px;
    height: 820px;
    overflow: hidden;
    background: #070B12;
    color: #F8FAFC;
    font-family: -apple-system, BlinkMacSystemFont, "SF Pro Display", "PingFang SC", "Inter", sans-serif;
    -webkit-font-smoothing: antialiased;
  }}
  .stage {{
    position: relative;
    width: 1440px;
    height: 820px;
    padding: 26px 34px 30px;
    background:
      radial-gradient(900px 460px at 26% 14%, rgba(56, 189, 248, 0.14), transparent 62%),
      radial-gradient(760px 480px at 84% 78%, rgba(99, 102, 241, 0.14), transparent 64%),
      radial-gradient(620px 320px at 56% 96%, rgba(16, 185, 129, 0.10), transparent 62%),
      linear-gradient(155deg, #090D16 0%, #0E1420 55%, #0A0F1A 100%);
    display: flex;
    flex-direction: column;
    gap: 18px;
  }}
  .stage::before {{
    content: "";
    position: absolute;
    inset: 0;
    background-image: radial-gradient(rgba(148, 163, 184, 0.14) 1px, transparent 1px);
    background-size: 24px 24px;
    mask-image: radial-gradient(ellipse at 50% 45%, black 35%, transparent 90%);
    pointer-events: none;
  }}

  /* Top Brand Strip */
  .brand-bar {{
    position: relative;
    z-index: 2;
    display: flex;
    align-items: center;
    justify-content: space-between;
    padding: 0 4px;
  }}
  .brand-left {{
    display: flex;
    align-items: center;
    gap: 12px;
  }}
  .brand-icon {{
    width: 34px;
    height: 34px;
    border-radius: 9px;
    box-shadow: 0 4px 14px rgba(0, 0, 0, 0.45), 0 0 0 1px rgba(255, 255, 255, 0.14);
    object-fit: cover;
  }}
  .brand-name {{
    font-size: 21px;
    font-weight: 700;
    letter-spacing: -0.025em;
    color: #FFFFFF;
  }}
  .brand-sep {{
    width: 1px;
    height: 16px;
    background: rgba(148, 163, 184, 0.28);
  }}
  .brand-tag {{
    font-size: 14px;
    font-weight: 500;
    color: #94A3B8;
    letter-spacing: 0.01em;
  }}
  .brand-pill {{
    display: inline-flex;
    align-items: center;
    gap: 8px;
    height: 28px;
    padding: 0 12px;
    border-radius: 999px;
    background: rgba(255, 255, 255, 0.05);
    border: 1px solid rgba(255, 255, 255, 0.11);
    font-family: ui-monospace, "SF Mono", Menlo, monospace;
    font-size: 12px;
    color: #CBD5E1;
  }}
  .brand-pill-dot {{
    width: 7px;
    height: 7px;
    border-radius: 50%;
    background: #34D399;
    box-shadow: 0 0 8px rgba(52, 211, 153, 0.75);
  }}

  /* Main Two-Column Composition */
  .hero-grid {{
    position: relative;
    z-index: 2;
    flex: 1;
    display: grid;
    grid-template-columns: 928px 1fr;
    gap: 22px;
    min-height: 0;
  }}

  /* Left: macOS Display Frame + Notch Pet + Pixel Office */
  .mac-frame {{
    position: relative;
    border-radius: 18px;
    background: #121620;
    border: 1px solid rgba(255, 255, 255, 0.13);
    box-shadow:
      0 30px 70px rgba(0, 0, 0, 0.62),
      0 2px 0 rgba(255, 255, 255, 0.06) inset;
    display: flex;
    flex-direction: column;
    overflow: hidden;
  }}
  .mac-menubar {{
    position: relative;
    height: 36px;
    background: linear-gradient(180deg, #181D29 0%, #131722 100%);
    border-bottom: 1px solid rgba(255, 255, 255, 0.07);
    display: flex;
    align-items: center;
    justify-content: space-between;
    padding: 0 16px;
    font-size: 12px;
    color: #94A3B8;
  }}
  .mac-menu-left {{
    display: flex;
    align-items: center;
    gap: 14px;
    max-width: 280px;
  }}
  .traffic-dots {{
    display: inline-flex;
    gap: 7px;
  }}
  .traffic-dots i {{
    width: 10px;
    height: 10px;
    border-radius: 50%;
    display: block;
  }}
  .traffic-dots i:nth-child(1) {{ background: #FF5F57; }}
  .traffic-dots i:nth-child(2) {{ background: #FEBC2E; }}
  .traffic-dots i:nth-child(3) {{ background: #28C840; }}
  .win-title {{
    font-weight: 600;
    color: #E2E8F0;
    font-size: 12.5px;
  }}
  .mac-menu-right {{
    display: flex;
    align-items: center;
    justify-content: flex-end;
    gap: 8px;
    max-width: 280px;
  }}
  .win-chip {{
    display: inline-flex;
    align-items: center;
    gap: 5px;
    height: 22px;
    padding: 0 10px;
    border-radius: 999px;
    background: rgba(255, 255, 255, 0.055);
    border: 1px solid rgba(255, 255, 255, 0.09);
    font-size: 11px;
    color: #CBD5E1;
    white-space: nowrap;
  }}
  .win-chip.is-ok i {{
    width: 6px;
    height: 6px;
    border-radius: 50%;
    background: #34D399;
    display: inline-block;
  }}
  .win-chip.is-upd {{
    background: rgba(16, 185, 129, 0.14);
    border-color: rgba(16, 185, 129, 0.34);
    color: #6EE7B7;
    font-family: ui-monospace, Menlo, monospace;
  }}
  .notch-anchor {{
    position: absolute;
    top: 0;
    left: 50%;
    transform: translateX(-50%);
    z-index: 6;
    display: flex;
    flex-direction: column;
    align-items: center;
  }}
  canvas#notchCanvas {{
    width: 286px;
    height: 36px;
    display: block;
  }}

  .office-stage-wrap {{
    position: relative;
    flex: 1;
    padding: 12px 14px 10px;
    background: #0E121B;
    display: flex;
    flex-direction: column;
    gap: 10px;
    min-height: 0;
  }}
  canvas#officeCanvas {{
    width: 900px;
    height: 556px;
    border-radius: 12px;
    display: block;
    box-shadow: inset 0 0 0 1px rgba(255, 255, 255, 0.08);
  }}

  /* Bottom Omni Dock */
  .omni-dock {{
    height: 54px;
    border-radius: 12px;
    background: rgba(22, 28, 40, 0.96);
    border: 1px solid rgba(255, 255, 255, 0.10);
    padding: 0 12px;
    display: flex;
    align-items: center;
    justify-content: space-between;
    gap: 12px;
  }}
  .vendor-row {{
    display: flex;
    align-items: center;
    gap: 6px;
  }}
  .vendor-chip {{
    width: 28px;
    height: 28px;
    border-radius: 8px;
    background: rgba(255, 255, 255, 0.06);
    border: 1px solid rgba(255, 255, 255, 0.08);
    display: grid;
    place-items: center;
    color: #E2E8F0;
  }}
  .vendor-chip svg {{
    width: 15px;
    height: 15px;
  }}
  .dock-input {{
    flex: 1;
    min-width: 0;
    font-size: 13px;
    color: #CBD5E1;
    white-space: nowrap;
    overflow: hidden;
    text-overflow: ellipsis;
  }}
  .dock-btn {{
    height: 34px;
    padding: 0 14px;
    border-radius: 9px;
    background: #F8FAFC;
    color: #0F172A;
    font-size: 12.5px;
    font-weight: 650;
    display: inline-flex;
    align-items: center;
    gap: 6px;
    white-space: nowrap;
    box-shadow: 0 2px 8px rgba(0, 0, 0, 0.25);
  }}

  /* Right Column: iPhone Mobile Companion + 2x2 Capability Grid */
  .side-stack {{
    display: flex;
    flex-direction: column;
    gap: 16px;
    min-height: 0;
  }}
  .iphone-card {{
    flex: 1;
    border-radius: 26px;
    background: linear-gradient(170deg, #161B26 0%, #0E121A 100%);
    border: 2px solid rgba(255, 255, 255, 0.14);
    box-shadow:
      0 24px 56px rgba(0, 0, 0, 0.55),
      inset 0 1px 0 rgba(255, 255, 255, 0.10);
    padding: 12px 16px 12px;
    display: flex;
    flex-direction: column;
    gap: 10px;
  }}
  .iphone-island {{
    align-self: center;
    width: 118px;
    height: 24px;
    border-radius: 999px;
    background: #000000;
    border: 1px solid rgba(255, 255, 255, 0.08);
    display: flex;
    align-items: center;
    justify-content: space-between;
    padding: 0 10px;
  }}
  .iphone-island-dot {{
    width: 7px;
    height: 7px;
    border-radius: 50%;
    background: #34D399;
  }}
  .iphone-island-cam {{
    width: 8px;
    height: 8px;
    border-radius: 50%;
    background: #1E293B;
    box-shadow: inset 0 0 0 1.5px #0F172A;
  }}
  .iphone-top {{
    display: flex;
    align-items: center;
    justify-content: space-between;
    padding: 2px 2px 0;
  }}
  .iphone-top strong {{
    font-size: 14px;
    font-weight: 650;
    color: #F8FAFC;
  }}
  .iphone-net {{
    display: inline-flex;
    align-items: center;
    gap: 5px;
    font-size: 11px;
    color: #6EE7B7;
    background: rgba(16, 185, 129, 0.12);
    border: 1px solid rgba(16, 185, 129, 0.28);
    padding: 3px 8px;
    border-radius: 999px;
  }}
  .iphone-net i {{
    width: 5px;
    height: 5px;
    border-radius: 50%;
    background: #34D399;
    display: inline-block;
  }}

  .takeover-panel {{
    border-radius: 14px;
    background: #090D15;
    border: 1px solid rgba(245, 158, 11, 0.34);
    padding: 12px 13px;
    display: grid;
    gap: 8px;
  }}
  .takeover-tag {{
    display: inline-flex;
    align-items: center;
    gap: 6px;
    font-family: ui-monospace, Menlo, monospace;
    font-size: 10.5px;
    font-weight: 600;
    color: #FBBF24;
    letter-spacing: 0.02em;
  }}
  .takeover-tag i {{
    width: 6px;
    height: 6px;
    border-radius: 50%;
    background: #F59E0B;
    display: inline-block;
  }}
  .takeover-viewport {{
    height: 92px;
    border-radius: 9px;
    background:
      linear-gradient(135deg, rgba(30, 41, 59, 0.72), rgba(15, 23, 42, 0.92));
    border: 1px solid rgba(255, 255, 255, 0.08);
    padding: 10px 12px;
    display: flex;
    flex-direction: column;
    justify-content: space-between;
  }}
  .tv-urlbar {{
    height: 18px;
    border-radius: 5px;
    background: rgba(255, 255, 255, 0.06);
    display: flex;
    align-items: center;
    padding: 0 8px;
    font-family: ui-monospace, Menlo, monospace;
    font-size: 10px;
    color: #94A3B8;
  }}
  .tv-gate-title {{
    font-size: 13px;
    font-weight: 600;
    color: #F8FAFC;
  }}
  .tv-gate-sub {{
    font-size: 11px;
    color: #94A3B8;
    line-height: 1.35;
  }}
  .takeover-btn {{
    height: 30px;
    border-radius: 8px;
    background: rgba(245, 158, 11, 0.16);
    border: 1px solid rgba(245, 158, 11, 0.45);
    color: #FDE68A;
    font-size: 12px;
    font-weight: 600;
    display: grid;
    place-items: center;
  }}

  .gate-panel {{
    border-radius: 14px;
    background: rgba(255, 255, 255, 0.045);
    border: 1px solid rgba(255, 255, 255, 0.10);
    padding: 12px 13px;
    display: grid;
    gap: 8px;
  }}
  .gate-kicker {{
    font-family: ui-monospace, Menlo, monospace;
    font-size: 10px;
    letter-spacing: 0.06em;
    color: #94A3B8;
  }}
  .gate-title {{
    font-size: 14px;
    font-weight: 650;
    color: #FFFFFF;
  }}
  .gate-meta {{
    font-size: 11.5px;
    color: #94A3B8;
  }}
  .gate-btn {{
    height: 32px;
    border-radius: 8px;
    background: #FFFFFF;
    color: #090D16;
    font-size: 12.5px;
    font-weight: 650;
    display: grid;
    place-items: center;
  }}

  .feed-panel {{
    border-radius: 12px;
    background: rgba(255, 255, 255, 0.03);
    border: 1px solid rgba(255, 255, 255, 0.08);
    padding: 9px 12px;
    display: grid;
    gap: 6px;
  }}
  .feed-kicker {{
    font-family: ui-monospace, Menlo, monospace;
    font-size: 9.5px;
    letter-spacing: 0.06em;
    color: #64748B;
  }}
  .feed-row {{
    font-size: 11px;
    line-height: 1.35;
    color: #CBD5E1;
    white-space: nowrap;
    overflow: hidden;
    text-overflow: ellipsis;
  }}
  .feed-row.is-ok span {{
    color: #A7F3D0;
  }}
  .feed-row.is-info span {{
    color: #BAE6FD;
  }}

  .phone-tabbar {{
    margin-top: auto;
    display: grid;
    grid-template-columns: repeat(4, 1fr);
    gap: 6px;
    padding: 6px;
    border-radius: 14px;
    background: rgba(255, 255, 255, 0.04);
    border: 1px solid rgba(255, 255, 255, 0.08);
  }}
  .phone-tab {{
    height: 26px;
    border-radius: 9px;
    display: grid;
    place-items: center;
    font-size: 11px;
    font-weight: 500;
    color: #94A3B8;
  }}
  .phone-tab.is-on {{
    background: rgba(255, 255, 255, 0.11);
    color: #F8FAFC;
    font-weight: 600;
  }}

  .caps-grid {{
    display: grid;
    grid-template-columns: 1fr 1fr;
    gap: 10px;
  }}
  .cap-card {{
    border-radius: 12px;
    background: rgba(20, 26, 38, 0.90);
    border: 1px solid rgba(255, 255, 255, 0.09);
    padding: 11px 12px;
    display: grid;
    gap: 3px;
  }}
  .cap-card strong {{
    font-size: 12.5px;
    font-weight: 600;
    color: #F1F5F9;
  }}
  .cap-card span {{
    font-size: 11px;
    color: #94A3B8;
    line-height: 1.3;
  }}
</style>
</head>
<body>
<div class="stage">
  <div class="brand-bar">
    <div class="brand-left">
      <img class="brand-icon" src="{icon_uri}" alt="Veeco" />
      <span class="brand-name">Veeco</span>
      <span class="brand-sep"></span>
      <span class="brand-tag">{copy["tagline"]}</span>
    </div>
    <div class="brand-pill">
      <span class="brand-pill-dot"></span>
      <span>{copy["meta_pill"]}</span>
    </div>
  </div>

  <div class="hero-grid">
    <div class="mac-frame">
      <div class="mac-menubar">
        <div class="mac-menu-left">
          <span class="traffic-dots"><i></i><i></i><i></i></span>
          <span class="win-title">{copy["win_title"]}</span>
        </div>
        <div class="notch-anchor">
          <canvas id="notchCanvas"></canvas>
        </div>
        <div class="mac-menu-right">
          <span class="win-chip is-ok"><i></i>{copy["win_pool"]}</span>
          <span class="win-chip is-upd">{copy["win_update"]}</span>
        </div>
      </div>

      <div class="office-stage-wrap">
        <canvas id="officeCanvas"></canvas>
        <div class="omni-dock">
          <div class="vendor-row">{vendor_svgs}</div>
          <div class="dock-input">{copy["dock_prompt"]}</div>
          <div class="dock-btn">{copy["dock_btn"]} →</div>
        </div>
      </div>
    </div>

    <div class="side-stack">
      <div class="iphone-card">
        <div class="iphone-island">
          <span class="iphone-island-dot"></span>
          <span class="iphone-island-cam"></span>
        </div>
        <div class="iphone-top">
          <strong>{copy["phone_hdr"]}</strong>
          <span class="iphone-net"><i></i>{copy["phone_net"]}</span>
        </div>

        <div class="takeover-panel">
          <div class="takeover-tag"><i></i>{copy["takeover_tag"]}</div>
          <div class="takeover-viewport">
            <div class="tv-urlbar">https://portal.example.com/auth</div>
            <div>
              <div class="tv-gate-title">{copy["takeover_title"]}</div>
              <div class="tv-gate-sub">{copy["takeover_sub"]}</div>
            </div>
          </div>
          <div class="takeover-btn">{copy["takeover_btn"]}</div>
        </div>

        <div class="gate-panel">
          <div class="gate-kicker">{copy["gate_kicker"]}</div>
          <div class="gate-title">{copy["gate_title"]}</div>
          <div class="gate-meta">{copy["gate_meta"]}</div>
          <div class="gate-btn">{copy["gate_btn"]}</div>
        </div>

        <div class="feed-panel">
          <div class="feed-kicker">{copy["feed_kicker"]}</div>
          {feed_rows_html}
        </div>

        <div class="phone-tabbar">{phone_tabs_html}</div>
      </div>

      <div class="caps-grid">
        {"".join(f'<div class="cap-card"><strong>{t}</strong><span>{d}</span></div>' for t, d in copy["caps"])}
      </div>
    </div>
  </div>
</div>

<script>
{sprites_js}
</script>
<script>
(function() {{
  const COPY = {json.dumps(copy, ensure_ascii=False)};
  const dpr = 2;

  function roundRect(ctx, x, y, w, h, r) {{
    const rr = Math.min(r, w / 2, h / 2);
    ctx.beginPath();
    ctx.moveTo(x + rr, y);
    ctx.arcTo(x + w, y, x + w, y + h, rr);
    ctx.arcTo(x + w, y + h, x, y + h, rr);
    ctx.arcTo(x, y + h, x, y, rr);
    ctx.arcTo(x, y, x + w, y, rr);
    ctx.closePath();
  }}

  function setup(canvas, w, h) {{
    canvas.width = w * dpr;
    canvas.height = h * dpr;
    const ctx = canvas.getContext('2d');
    ctx.setTransform(dpr, 0, 0, dpr, 0, 0);
    ctx.imageSmoothingEnabled = false;
    return ctx;
  }}

  // 1. Render Notch Pet
  (function drawNotch() {{
    const c = document.getElementById('notchCanvas');
    const w = 286, h = 36;
    const ctx = setup(c, w, h);
    const pillW = 274, pillH = 29, px = (w - pillW) / 2, py = 0;
    ctx.fillStyle = '#000000';
    ctx.beginPath();
    ctx.moveTo(px, py);
    ctx.lineTo(px + pillW, py);
    ctx.lineTo(px + pillW, py + pillH - 11);
    ctx.arcTo(px + pillW, py + pillH, px + pillW - 11, py + pillH, 11);
    ctx.lineTo(px + 11, py + pillH);
    ctx.arcTo(px, py + pillH, px, py + pillH - 11, 11);
    ctx.closePath();
    ctx.fill();
    ctx.strokeStyle = 'rgba(255,255,255,0.12)';
    ctx.lineWidth = 1;
    ctx.stroke();

    // Camera lens
    ctx.fillStyle = '#141D2F';
    ctx.beginPath();
    ctx.arc(w / 2, 13, 3.6, 0, Math.PI * 2);
    ctx.fill();
    ctx.fillStyle = '#38BDF8';
    ctx.beginPath();
    ctx.arc(w / 2 - 1, 12, 1.1, 0, Math.PI * 2);
    ctx.fill();

    // Left sprites + badge
    if (window.PixelSprites) {{
      window.PixelSprites.drawAgent(ctx, {{ id: 'codex', shirt: '#3B82F6', x: px + 22, y: 26, scale: 1.25, mood: 'running', facing: 1, t: 820 }});
      window.PixelSprites.drawAgent(ctx, {{ id: 'claude', shirt: '#F59E0B', x: px + 44, y: 26, scale: 1.25, mood: 'running', facing: 1, t: 1240 }});
      window.PixelSprites.drawAgent(ctx, {{ id: 'antigravity', shirt: '#0EA5E9', x: px + pillW - 56, y: 26, scale: 1.25, mood: 'blocked', facing: -1, t: 540 }});
    }}
    ctx.fillStyle = 'rgba(56, 189, 248, 0.22)';
    roundRect(ctx, px + 60, 7, 48, 16, 8);
    ctx.fill();
    ctx.fillStyle = '#E0F2FE';
    ctx.font = '600 9px -apple-system, sans-serif';
    ctx.textAlign = 'center';
    ctx.fillText(COPY.notch_running, px + 84, 18);

    ctx.fillStyle = 'rgba(245, 158, 11, 0.25)';
    roundRect(ctx, px + pillW - 42, 7, 34, 16, 8);
    ctx.fill();
    ctx.fillStyle = '#FCD34D';
    ctx.fillText('!1  ✓', px + pillW - 25, 18);
  }})();

  // 2. Render Crisp Pixel Office
  (function drawOffice() {{
    const c = document.getElementById('officeCanvas');
    const W = 900, H = 556;
    const ctx = setup(c, W, H);
    const t = 1480;

    ctx.fillStyle = '#121826';
    ctx.fillRect(0, 0, W, H);

    const rx = 14, ry = 14, rw = W - 28, rh = H - 28;
    ctx.save();
    roundRect(ctx, rx, ry, rw, rh, 12);
    ctx.clip();
    ctx.fillStyle = '#182132';
    ctx.fillRect(rx, ry, rw, rh);
    const tile = 24;
    ctx.fillStyle = '#1C263A';
    for (let y = ry; y < ry + rh; y += tile) {{
      for (let x = rx; x < rx + rw; x += tile) {{
        if (((Math.floor((x - rx) / tile) + Math.floor((y - ry) / tile)) % 2) === 0) {{
          ctx.fillRect(x, y, tile, tile);
        }}
      }}
    }}

    // Top Wall + Trim
    const wallH = 52;
    ctx.fillStyle = '#212D42';
    ctx.fillRect(rx, ry, rw, wallH);
    ctx.fillStyle = '#334155';
    ctx.fillRect(rx, ry + wallH - 4, rw, 4);

    // Wall signs
    ctx.fillStyle = '#0F172A';
    roundRect(ctx, rx + 20, ry + 11, 140, 26, 6);
    ctx.fill();
    ctx.fillStyle = '#34D399';
    ctx.beginPath();
    ctx.arc(rx + 33, ry + 24, 4, 0, Math.PI * 2);
    ctx.fill();
    ctx.fillStyle = '#E2E8F0';
    ctx.font = '600 11px ui-monospace, Menlo, monospace';
    ctx.fillText('SQLITE · ISOLATED', rx + 44, ry + 28);

    ctx.fillStyle = '#0F172A';
    roundRect(ctx, rx + rw - 166, ry + 11, 146, 26, 6);
    ctx.fill();
    ctx.fillStyle = '#38BDF8';
    ctx.font = '600 11px ui-monospace, Menlo, monospace';
    ctx.fillText('7-STAGE · PIPELINE', rx + rw - 154, ry + 28);

    ctx.fillStyle = '#38BDF8';
    ctx.font = '700 13px ui-monospace, Menlo, monospace';
    ctx.textAlign = 'center';
    ctx.fillText('VEECO  ·  STUDIO  24×13', rx + rw / 2, ry + 29);
    ctx.textAlign = 'left';

    // West Cafe & East Lounge zones
    const wingW = 166, wingY = ry + wallH + 14, wingH = rh - wallH - 28;
    const westX = rx + 14, eastX = rx + rw - wingW - 14;

    ctx.fillStyle = '#262120';
    roundRect(ctx, westX, wingY, wingW, wingH, 10);
    ctx.fill();
    ctx.strokeStyle = 'rgba(217, 155, 88, 0.25)';
    ctx.lineWidth = 1;
    roundRect(ctx, westX + 3, wingY + 3, wingW - 6, wingH - 6, 8);
    ctx.stroke();

    ctx.fillStyle = '#182436';
    roundRect(ctx, eastX, wingY, wingW, wingH, 10);
    ctx.fill();
    ctx.strokeStyle = 'rgba(56, 189, 248, 0.22)';
    roundRect(ctx, eastX + 3, wingY + 3, wingW - 6, wingH - 6, 8);
    ctx.stroke();

    ctx.fillStyle = '#94A3B8';
    ctx.font = '600 11px sans-serif';
    ctx.fillText(COPY.cafe_label, westX + 12, wingY + 22);
    ctx.fillText(COPY.gym_label, eastX + 12, wingY + 22);

    // West Cafe furniture: espresso bar + round table + warm rug + DeepSeek sipping coffee + orange cat
    ctx.fillStyle = '#78350F';
    roundRect(ctx, westX + 14, wingY + 38, 100, 26, 5);
    ctx.fill();
    ctx.fillStyle = '#334155';
    roundRect(ctx, westX + 20, wingY + 42, 26, 18, 3);
    ctx.fill();
    ctx.fillStyle = '#EF4444';
    ctx.fillRect(westX + 24, wingY + 45, 4, 4);
    ctx.fillStyle = '#D97706';
    roundRect(ctx, westX + 54, wingY + 44, 22, 14, 3);
    ctx.fill();

    // Cafe warm rug & bistro table
    ctx.fillStyle = 'rgba(180, 83, 9, 0.22)';
    roundRect(ctx, westX + 18, wingY + 122, 130, 84, 10);
    ctx.fill();
    ctx.fillStyle = '#92400E';
    ctx.beginPath();
    ctx.arc(westX + 114, wingY + 178, 18, 0, Math.PI * 2);
    ctx.fill();
    ctx.fillStyle = '#D49557';
    ctx.beginPath();
    ctx.arc(westX + 114, wingY + 175, 16, 0, Math.PI * 2);
    ctx.fill();
    ctx.fillStyle = '#FFFFFF';
    ctx.fillRect(westX + 110, wingY + 172, 7, 6);

    // West bookshelf at bottom
    ctx.fillStyle = '#451A03';
    roundRect(ctx, westX + 52, wingY + wingH - 54, 96, 36, 5);
    ctx.fill();
    ['#3B82F6', '#F59E0B', '#10B981', '#EC4899', '#38BDF8', '#A855F7'].forEach((col, i) => {{
      ctx.fillStyle = col;
      ctx.fillRect(westX + 58 + i * 14, wingY + wingH - 48, 9, 22);
    }});

    // East Lounge furniture: sofa + server rack + treadmill + shiba + calico cat
    // Server rack with blinking telemetry LEDs
    ctx.fillStyle = '#0F172A';
    roundRect(ctx, eastX + 16, wingY + 38, 86, 46, 6);
    ctx.fill();
    ctx.strokeStyle = '#334155';
    ctx.strokeRect(eastX + 16, wingY + 38, 86, 46);
    for (let row = 0; row < 3; row++) {{
      ctx.fillStyle = '#1E293B';
      ctx.fillRect(eastX + 22, wingY + 44 + row * 12, 74, 8);
      ctx.fillStyle = row === 0 ? '#34D399' : '#38BDF8';
      ctx.fillRect(eastX + 26, wingY + 46 + row * 12, 4, 4);
      ctx.fillStyle = '#64748B';
      ctx.fillRect(eastX + 36, wingY + 47 + row * 12, 52, 2);
    }}

    // Cozy lounge sofa & rug
    ctx.fillStyle = 'rgba(56, 189, 248, 0.14)';
    roundRect(ctx, eastX + 18, wingY + 126, 130, 92, 10);
    ctx.fill();
    ctx.fillStyle = '#1E3A5F';
    roundRect(ctx, eastX + 26, wingY + 138, 114, 34, 8);
    ctx.fill();
    ctx.fillStyle = '#2563EB';
    roundRect(ctx, eastX + 34, wingY + 144, 46, 20, 5);
    ctx.fill();
    roundRect(ctx, eastX + 86, wingY + 144, 46, 20, 5);
    ctx.fill();

    // Treadmill bottom-left of east zone
    ctx.fillStyle = '#334155';
    roundRect(ctx, eastX + 18, wingY + wingH - 72, 72, 44, 6);
    ctx.fill();
    ctx.fillStyle = '#0F172A';
    ctx.fillRect(eastX + 24, wingY + wingH - 64, 54, 28);
    ctx.fillStyle = '#475569';
    ctx.fillRect(eastX + 76, wingY + wingH - 78, 8, 52);

    if (window.PixelSprites) {{
      window.PixelSprites.drawAgent(ctx, {{
        id: 'deepseek', shirt: '#6366F1', x: westX + 62, y: wingY + 158, scale: 2.3, mood: 'coffee', facing: 1, t: 1900,
      }});
      window.PixelSprites.drawPet(ctx, {{ kind: 'orange-cat', x: westX + 114, y: wingY + 146, scale: 1.8, t: 400, state: 'walk', dir: -1 }});
      window.PixelSprites.drawAgent(ctx, {{
        id: 'openclaw', shirt: '#0EA5E9', x: eastX + 54, y: wingY + 290, scale: 2.2, mood: 'stretch', facing: 1, t: 1100,
      }});
      window.PixelSprites.drawPet(ctx, {{ kind: 'shiba', x: eastX + 112, y: wingY + 216, scale: 1.85, t: 700, state: 'walk', dir: -1 }});
    }}

    // Potted pixel plants
    function drawPlant(px, py) {{
      ctx.fillStyle = '#92400E';
      ctx.fillRect(px - 9, py, 18, 13);
      ctx.fillStyle = '#B45309';
      ctx.fillRect(px - 11, py - 3, 22, 4);
      ctx.fillStyle = '#15803D';
      ctx.fillRect(px - 11, py - 15, 22, 12);
      ctx.fillStyle = '#22C55E';
      ctx.fillRect(px - 7, py - 21, 14, 12);
    }}
    drawPlant(westX + 140, wingY + 54);
    drawPlant(eastX + 140, wingY + 54);
    drawPlant(westX + 26, wingY + wingH - 22);
    drawPlant(eastX + 140, wingY + wingH - 22);

    // CEO Executive Suite
    const gridLeft = westX + wingW + 18;
    const gridRight = eastX - 18;
    const gridW = gridRight - gridLeft;
    const ceoW = 290, ceoH = 84;
    const ceoX = gridLeft + (gridW - ceoW) / 2;
    const ceoY = ry + wallH + 14;
    ctx.fillStyle = '#1E293B';
    roundRect(ctx, ceoX, ceoY, ceoW, ceoH, 10);
    ctx.fill();
    ctx.strokeStyle = 'rgba(229, 186, 125, 0.55)';
    ctx.lineWidth = 1.4;
    roundRect(ctx, ceoX, ceoY, ceoW, ceoH, 10);
    ctx.stroke();
    ctx.fillStyle = '#E5BA7D';
    ctx.font = '700 10.5px sans-serif';
    ctx.fillText(COPY.ceo_label, ceoX + 12, ceoY + 17);
    if (window.PixelSprites) {{
      window.PixelSprites.drawAgent(ctx, {{
        id: 'ceo', shirt: '#E5BA7D', x: ceoX + ceoW / 2, y: ceoY + 46, scale: 2.15, mood: 'chat', seated: true, accessory: 'crown', t: 1350,
      }});
    }}
    ctx.fillStyle = '#78350F';
    roundRect(ctx, ceoX + ceoW / 2 - 44, ceoY + 42, 88, 26, 4);
    ctx.fill();
    ctx.fillStyle = '#B45309';
    roundRect(ctx, ceoX + ceoW / 2 - 44, ceoY + 42, 88, 12, 4);
    ctx.fill();

    // 6-Desk Grid
    const desksTop = ceoY + ceoH + 34;
    const colGap = gridW / 3;
    const rowGap = 152;
    const deskW = 112;

    const centers = [];
    COPY.desks.forEach((d, idx) => {{
      const col = idx % 3;
      const row = Math.floor(idx / 3);
      const cx = gridLeft + col * colGap + colGap / 2;
      const cy = desksTop + row * rowGap + 42;
      centers.push({{ cx, cy, d }});
    }});

    // Collaboration dash line
    ctx.save();
    ctx.setLineDash([6, 4]);
    ctx.strokeStyle = 'rgba(56, 189, 248, 0.45)';
    ctx.lineWidth = 1.8;
    ctx.beginPath();
    ctx.moveTo(centers[0].cx, centers[0].cy + 8);
    ctx.lineTo(centers[2].cx, centers[2].cy + 8);
    ctx.stroke();
    ctx.beginPath();
    ctx.moveTo(centers[2].cx, centers[2].cy + 8);
    ctx.lineTo(centers[5].cx, centers[5].cy - 10);
    ctx.stroke();
    ctx.restore();

    centers.forEach(({{ cx, cy, d }}, idx) => {{
      const isSelected = idx === 1;
      if (isSelected) {{
        ctx.save();
        ctx.strokeStyle = 'rgba(245, 158, 11, 0.78)';
        ctx.lineWidth = 2;
        roundRect(ctx, cx - deskW / 2 - 12, cy - 52, deskW + 24, 118, 12);
        ctx.stroke();
        ctx.restore();
      }}

      // Seated sprite (pass 'running' for done desk so green check bubble doesn't collide with top status pill)
      if (d.status !== 'coffee' && window.PixelSprites) {{
        const mood = d.status === 'blocked' ? 'blocked' : 'running';
        window.PixelSprites.drawAgent(ctx, {{
          id: d.agent, shirt: d.shirt, variant: idx % 3,
          x: cx, y: cy + 5, scale: 2.35, mood, seated: true, t: t + idx * 310,
        }});
      }}

      // Desk wood body
      const dx = cx - deskW / 2;
      const dy = cy;
      ctx.fillStyle = '#D49557';
      roundRect(ctx, dx, dy, deskW, 18, 4);
      ctx.fill();
      ctx.fillStyle = '#8F5B2D';
      ctx.fillRect(dx + 2, dy + 16, deskW - 4, 13);
      ctx.fillStyle = '#5C3819';
      ctx.fillRect(dx + 2, dy + 27, deskW - 4, 3);

      // Monitor
      const monColor = d.status === 'blocked' ? '#F59E0B' : (d.status === 'done' ? '#34D399' : (d.status === 'coffee' ? '#475569' : '#38BDF8'));
      ctx.fillStyle = '#0F172A';
      roundRect(ctx, cx - 18, dy + 3, 36, 15, 2);
      ctx.fill();
      ctx.fillStyle = monColor;
      ctx.fillRect(cx - 15, dy + 5, 30, 10);

      if (d.status !== 'coffee' && window.PixelSprites) {{
        window.PixelSprites.drawTypingHands(ctx, cx, dy + 13, d.status === 'done' ? 'done' : 'running', t + idx * 210);
      }}

      // Top status pill cleanly above head
      const bColor = d.status === 'blocked' ? '#F59E0B' : (d.status === 'done' ? '#10B981' : (d.status === 'coffee' ? '#64748B' : '#2563EB'));
      ctx.fillStyle = 'rgba(15, 23, 42, 0.94)';
      ctx.strokeStyle = bColor;
      ctx.lineWidth = 1.2;
      roundRect(ctx, cx - 38, cy - 69, 76, 18, 9);
      ctx.fill();
      ctx.stroke();
      ctx.fillStyle = '#F8FAFC';
      ctx.font = '600 9.5px ui-monospace, Menlo, monospace';
      ctx.textAlign = 'center';
      ctx.fillText(d.badge, cx, cy - 57);

      // Plinth
      const pw = 124, ph = 24;
      const px = cx - pw / 2, py = dy + 36;
      ctx.fillStyle = 'rgba(15, 23, 42, 0.94)';
      ctx.strokeStyle = isSelected ? '#F59E0B' : '#334155';
      ctx.lineWidth = 1;
      roundRect(ctx, px, py, pw, ph, 7);
      ctx.fill();
      ctx.stroke();

      ctx.fillStyle = monColor;
      ctx.beginPath();
      ctx.arc(px + 10, py + ph / 2, 3.2, 0, Math.PI * 2);
      ctx.fill();

      ctx.fillStyle = '#F1F5F9';
      ctx.font = '600 10.5px sans-serif';
      ctx.textAlign = 'left';
      ctx.fillText(d.label, px + 18, py + 15.5);
    }});

    ctx.restore();
  }})();

  window.__HERO_READY = true;
}})();
</script>
</body>
</html>"""


def main() -> None:
    out_docs = ROOT / "docs" / "assets"
    out_docs.mkdir(parents=True, exist_ok=True)
    targets = [
        ("en", out_docs / "readme-hero.png", None),
        ("zh", out_docs / "readme-hero-zh.png", ROOT / "website" / "share.jpg"),
    ]
    with sync_playwright() as p:
        browser = p.chromium.launch()
        page = browser.new_page(viewport={"width": 1440, "height": 820}, device_scale_factor=2)
        for lang, png_out, jpg_out in targets:
            html_doc = build_html(lang)
            page.set_content(html_doc, wait_until="load")
            page.wait_for_function("() => window.__HERO_READY === true")
            raw_tmp = png_out.with_suffix(".raw.png")
            page.screenshot(path=str(raw_tmp))
            with Image.open(raw_tmp) as img:
                resized = img.resize((2200, 1252), Image.Resampling.LANCZOS)
                resized.save(png_out, format="PNG", optimize=True)
                if jpg_out is not None:
                    og = img.convert("RGB").resize((1280, 728), Image.Resampling.LANCZOS)
                    og.save(jpg_out, format="JPEG", quality=90, optimize=True)
            raw_tmp.unlink(missing_ok=True)
            print(f"Generated {png_out} ({png_out.stat().st_size // 1024} KB)")
            if jpg_out is not None:
                print(f"Generated {jpg_out} ({jpg_out.stat().st_size // 1024} KB)")
        browser.close()


if __name__ == "__main__":
    main()
