"""Human-like UX & Veeco design-norm probes and step recorder."""

from __future__ import annotations

import time
from dataclasses import asdict, dataclass, field
from pathlib import Path
from typing import Any, Callable

# JS probe executed after every step to verify Veeco UI norms + capture UX telemetry.
_PAGE_HEALTH_JS = r"""() => {
  const vw = window.innerWidth || 0;
  const vh = window.innerHeight || 0;
  const scrollW = document.documentElement ? document.documentElement.scrollWidth : vw;

  const isVisible = (el) => {
    if (!el) return false;
    const st = getComputedStyle(el);
    if (st.display === 'none' || st.visibility === 'hidden' || parseFloat(st.opacity || '1') === 0) return false;
    const r = el.getBoundingClientRect();
    return r.width > 1 && r.height > 1;
  };

  // VEECO-UI-001: zero visible bare <select> outside richPicker
  const bareSelects = Array.from(document.querySelectorAll('select')).filter(s => {
    if (s.closest('.select-pill.is-custom-picker')) return false;
    const st = getComputedStyle(s);
    if (st.display === 'none' || st.visibility === 'hidden') return false;
    const r = s.getBoundingClientRect();
    return r.width > 2 && r.height > 2;
  }).map(s => s.id || s.name || s.className || 'select');

  // VEECO-UI-003: <dialog> must not autofocus its close button
  const openDialogs = Array.from(document.querySelectorAll('dialog[open]'));
  const dialogCloseAutofocus = openDialogs.some(d => {
    const ae = document.activeElement;
    return !!(ae && (ae.id === 'close' || ae.getAttribute('data-cmd') === 'closemodal') && d.contains(ae));
  });

  // Check if any open dialog or #apPopover overflows viewport bounds
  const clippedOverlays = [];
  for (const el of [...openDialogs, document.getElementById('apPopover')].filter(Boolean)) {
    if (!isVisible(el)) continue;
    const r = el.getBoundingClientRect();
    if (r.right > vw + 4 || r.left < -4 || r.bottom > vh + 4 || r.top < -4) {
      clippedOverlays.push({
        id: el.id || el.className || el.tagName,
        left: Math.round(r.left),
        top: Math.round(r.top),
        right: Math.round(r.right),
        bottom: Math.round(r.bottom),
        vw,
        vh,
      });
    }
  }

  // VEECO-UI-004: content stream vs composer horizontal alignment delta (<= 1.5px)
  const alignmentChecks = [];
  const pairs = [
    ['briefing', '#officeBriefingBubble .cf-stream', '#officeBriefingBubble .briefing-composer-card'],
    ['session', '.session-stream', '.session-composer-box'],
  ];
  for (const [name, selA, selB] of pairs) {
    const a = document.querySelector(selA);
    const b = document.querySelector(selB);
    if (a && b && isVisible(a) && isVisible(b)) {
      const ra = a.getBoundingClientRect();
      const rb = b.getBoundingClientRect();
      const leftDelta = Math.round(Math.abs(ra.left - rb.left) * 100) / 100;
      const rightDelta = Math.round(Math.abs(ra.right - rb.right) * 100) / 100;
      alignmentChecks.push({ name, left_delta_px: leftDelta, right_delta_px: rightDelta });
    }
  }

  // Broken visible images
  const brokenImages = Array.from(document.querySelectorAll('img')).filter(img => {
    if (!isVisible(img)) return false;
    return img.complete && img.naturalWidth === 0;
  }).map(img => img.getAttribute('src') || 'img');

  // Visible buttons missing accessible label
  const unlabeledButtons = Array.from(document.querySelectorAll('button')).filter(btn => {
    if (!isVisible(btn)) return false;
    const txt = (btn.innerText || btn.textContent || '').trim();
    const aria = (btn.getAttribute('aria-label') || btn.getAttribute('title') || btn.getAttribute('data-tip') || '').trim();
    return !txt && !aria;
  }).length;

  const visiblePrimaryBtns = Array.from(document.querySelectorAll('button.primary, button.btn-primary')).filter(isVisible).length;
  const visibleHeadings = Array.from(document.querySelectorAll('h1, h2, h3, .tb-crumb, .set-pane-title, #modalTitle')).filter(isVisible)
    .map(h => (h.innerText || '').trim())
    .filter(Boolean)
    .slice(0, 8);

  return {
    viewport: { width: vw, height: vh },
    overflow_px: Math.max(0, Math.round(scrollW - vw)),
    bare_selects: bareSelects,
    dialog_close_autofocus: dialogCloseAutofocus,
    clipped_overlays: clippedOverlays,
    alignment_checks: alignmentChecks,
    broken_images: brokenImages,
    unlabeled_buttons: unlabeledButtons,
    visible_primary_buttons: visiblePrimaryBtns,
    visible_headings: visibleHeadings,
    theme: document.documentElement?.dataset?.theme || 'light',
    skin: document.documentElement?.dataset?.bubbleSkin || document.body?.dataset?.skin || '',
    url: location.pathname + location.hash,
  };
}"""


@dataclass
class Finding:
    severity: str  # P0, P1, P2
    rule: str
    message: str
    step_slug: str
    branch_id: str
    evidence: str = ""

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)


@dataclass
class StepRecord:
    index: int
    slug: str
    label: str
    viewport: str
    status: str  # passed, warning, failed
    duration_ms: int
    screenshot: str
    probes: dict[str, Any] = field(default_factory=dict)
    console_errors: list[str] = field(default_factory=list)
    http_errors: list[str] = field(default_factory=list)
    notes: list[str] = field(default_factory=list)
    findings: list[dict[str, Any]] = field(default_factory=list)
    error: str = ""

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)


def probe_page_health(page: Any) -> dict[str, Any]:
    """Run DOM/UI norm & ergonomics probe on a Playwright page."""
    return page.evaluate(_PAGE_HEALTH_JS)


def evaluate_probe_findings(
    branch_id: str,
    step_slug: str,
    probes: dict[str, Any],
    console_errors: list[str],
    http_errors: list[str],
    *,
    allow_overflow: bool = False,
    allow_http_statuses: tuple[int, ...] = (),
) -> list[Finding]:
    """Convert raw probe telemetry into structured P0/P1/P2 findings."""
    out: list[Finding] = []
    if console_errors:
        for err in console_errors:
            if allow_http_statuses and "Failed to load resource" in err:
                if any(f"status of {code}" in err for code in allow_http_statuses):
                    continue
            rule = "VEECO-ENG-001" if "Content Security Policy" in err else "RUNTIME-ERROR"
            out.append(Finding("P0", rule, f"Console/Page error: {err}", step_slug, branch_id))
    for herr in http_errors:
        if any(f"HTTP {code} " in herr for code in allow_http_statuses):
            continue
        out.append(Finding("P0", "HTTP-ERROR", f"Unexpected failed request: {herr}", step_slug, branch_id))

    bare = probes.get("bare_selects") or []
    if bare:
        out.append(
            Finding(
                "P0",
                "VEECO-UI-001",
                f"Detected {len(bare)} visible bare <select> element(s): {', '.join(bare[:4])}",
                step_slug,
                branch_id,
            )
        )

    overflow = int(probes.get("overflow_px") or 0)
    if overflow > 0 and not allow_overflow:
        sev = "P0" if (probes.get("viewport") or {}).get("width", 1440) <= 760 else "P1"
        out.append(
            Finding(
                sev,
                "VEECO-UI-005",
                f"Horizontal overflow detected: +{overflow}px beyond viewport",
                step_slug,
                branch_id,
            )
        )

    if probes.get("dialog_close_autofocus"):
        out.append(
            Finding(
                "P1",
                "VEECO-UI-003",
                "Open <dialog> autofocused the close button instead of primary input/dialog container",
                step_slug,
                branch_id,
            )
        )

    for ov in probes.get("clipped_overlays") or []:
        out.append(
            Finding(
                "P1",
                "UX-OVERLAY-CLIP",
                f"Overlay {ov.get('id')} extends outside viewport ({ov.get('left')},{ov.get('top')}..{ov.get('right')},{ov.get('bottom')} vs {ov.get('vw')}x{ov.get('vh')})",
                step_slug,
                branch_id,
            )
        )

    for chk in probes.get("alignment_checks") or []:
        ld = float(chk.get("left_delta_px") or 0.0)
        rd = float(chk.get("right_delta_px") or 0.0)
        if ld > 1.5 or rd > 1.5:
            out.append(
                Finding(
                    "P1",
                    "VEECO-UI-004",
                    f"{chk.get('name')} stream/composer misalignment: left={ld}px right={rd}px (>1.5px)",
                    step_slug,
                    branch_id,
                )
            )

    broken = probes.get("broken_images") or []
    if broken:
        out.append(
            Finding(
                "P1",
                "UX-BROKEN-IMG",
                f"Broken visible image(s): {', '.join(broken[:4])}",
                step_slug,
                branch_id,
            )
        )

    unlabeled = int(probes.get("unlabeled_buttons") or 0)
    if unlabeled > 0:
        out.append(
            Finding(
                "P2",
                "UX-A11Y-LABEL",
                f"{unlabeled} visible button(s) lack text, aria-label, or tooltip",
                step_slug,
                branch_id,
            )
        )

    return out


class BranchRunnerContext:
    """Human-like walkthrough harness for one isolated branch."""

    def __init__(
        self,
        branch_id: str,
        shot_dir: Path,
        browser: Any,
        *,
        default_timeout_ms: int = 8000,
    ) -> None:
        self.branch_id = branch_id
        self.shot_dir = shot_dir
        self.shot_dir.mkdir(parents=True, exist_ok=True)
        self.browser = browser
        self.default_timeout_ms = default_timeout_ms
        self.steps: list[StepRecord] = []
        self.findings: list[Finding] = []
        self._pages: dict[str, Any] = {}
        self._contexts: list[Any] = []
        self._step_console: list[str] = []
        self._step_http: list[str] = []

    def new_page(
        self,
        name: str,
        *,
        width: int = 1440,
        height: int = 900,
        is_mobile: bool = False,
        device_scale_factor: int = 2,
    ) -> Any:
        ctx = self.browser.new_context(
            viewport={"width": width, "height": height},
            is_mobile=is_mobile,
            has_touch=is_mobile,
            device_scale_factor=device_scale_factor,
        )
        self._contexts.append(ctx)
        page = ctx.new_page()
        page.set_default_timeout(self.default_timeout_ms)

        def _on_pageerror(exc: Any) -> None:
            self._step_console.append(f"[{name}:pageerror] {exc}")

        def _on_console(msg: Any) -> None:
            mtype = getattr(msg, "type", "")
            text = getattr(msg, "text", str(msg))
            if mtype == "error" or "Content Security Policy" in text:
                self._step_console.append(f"[{name}:console:{mtype}] {text}")

        def _on_response(res: Any) -> None:
            if res.status >= 400:
                self._step_http.append(f"[{name}] HTTP {res.status} {res.url}")

        page.on("pageerror", _on_pageerror)
        page.on("console", _on_console)
        page.on("response", _on_response)
        self._pages[name] = page
        return page

    def close(self) -> None:
        for ctx in self._contexts:
            try:
                ctx.close()
            except Exception:
                pass
        self._contexts.clear()
        self._pages.clear()

    def pick_option(self, page: Any, select_id: str, value: str) -> None:
        page.locator(f'[data-picker-trigger="{select_id}"]').click()
        pop = page.locator("#apPopover")
        pop.wait_for(state="visible")
        pop.locator(f'.ap-popover-opt[data-value="{value}"]').click()
        pop.wait_for(state="detached")

    def mobile_go(self, page: Any, nav_key: str) -> None:
        if not page.locator(".mc-drawer-panel").is_visible():
            page.locator('[data-cmd="mopendrawer"]:visible').first.click()
            page.locator(".mc-drawer-panel").wait_for(state="visible")
        if nav_key == "mhome":
            page.locator('.mc-drawer-nav-item[data-cmd="mhome"]').click()
        else:
            page.locator(f'.mc-drawer-nav-item[data-cmd="page"][data-key="{nav_key}"]').click()
        page.locator(".mc-drawer-panel").wait_for(state="detached")

    def click_office_world(self, page: Any, wx: float, wy: float) -> None:
        pt = page.evaluate(
            "([x, y]) => window.officeWorldToClient ? window.officeWorldToClient(x, y) : null",
            [wx, wy],
        )
        if pt:
            page.mouse.click(pt["x"], pt["y"])
            return
        box = page.locator("#officeCanvas").bounding_box()
        if box:
            page.mouse.click(box["x"] + box["width"] * (wx / 960), box["y"] + box["height"] * (wy / 520))

    def step(
        self,
        slug: str,
        label: str,
        page: Any,
        fn: Callable[[], list[str] | str | None],
        *,
        allow_overflow: bool = False,
        allow_http_statuses: tuple[int, ...] = (),
        settle_ms: int = 180,
    ) -> StepRecord:
        idx = len(self.steps) + 1
        self._step_console = []
        self._step_http = []
        started = time.monotonic()
        notes: list[str] = []
        error_msg = ""
        try:
            res = fn()
            if isinstance(res, str) and res.strip():
                notes.append(res.strip())
            elif isinstance(res, list):
                notes.extend(str(x).strip() for x in res if str(x).strip())
            if settle_ms > 0:
                page.wait_for_timeout(settle_ms)
        except Exception as exc:
            error_msg = f"{type(exc).__name__}: {exc}"

        shot_path = self.shot_dir / f"{idx:02d}-{slug}.png"
        try:
            page.screenshot(path=str(shot_path))
            shot_str = str(shot_path)
        except Exception:
            shot_str = ""

        try:
            probes = probe_page_health(page)
        except Exception as exc:
            probes = {"probe_error": str(exc)}

        step_findings = evaluate_probe_findings(
            self.branch_id,
            slug,
            probes,
            list(self._step_console),
            list(self._step_http),
            allow_overflow=allow_overflow,
            allow_http_statuses=allow_http_statuses,
        )
        if error_msg:
            step_findings.insert(
                0,
                Finding("P0", "STEP-FAILED", error_msg, slug, self.branch_id, evidence=shot_str),
            )
        for item in step_findings:
            if not item.evidence:
                item.evidence = shot_str
        self.findings.extend(step_findings)

        vp = probes.get("viewport") or {}
        vp_str = f"{vp.get('width', '?')}x{vp.get('height', '?')}"
        has_p0 = any(f.severity == "P0" for f in step_findings)
        has_warn = any(f.severity in ("P1", "P2") for f in step_findings)
        status = "failed" if (error_msg or has_p0) else ("warning" if has_warn else "passed")

        rec = StepRecord(
            index=idx,
            slug=slug,
            label=label,
            viewport=vp_str,
            status=status,
            duration_ms=int((time.monotonic() - started) * 1000),
            screenshot=shot_str,
            probes=probes,
            console_errors=list(self._step_console),
            http_errors=list(self._step_http),
            notes=notes,
            findings=[f.to_dict() for f in step_findings],
            error=error_msg,
        )
        self.steps.append(rec)
        return rec
