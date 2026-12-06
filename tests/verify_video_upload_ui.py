"""Playwright E2E + visual screenshot check for PC Web & Mobile Web video upload & playback."""
from http.server import ThreadingHTTPServer
import os
from pathlib import Path
import shutil
import subprocess
import tempfile
import threading
from unittest.mock import patch

from playwright.sync_api import sync_playwright

from workbench.server import handler
from workbench.store import Store, digest, now


SHOT_DIR = Path(os.environ.get("VEECO_VIDEO_SHOTS", "/tmp/veeco-video-shots"))


def _make_sample_mp4(dest: Path) -> None:
    ffmpeg = shutil.which("ffmpeg")
    if not ffmpeg:
        raise RuntimeError("ffmpeg binary not found")
    subprocess.run(
        [
            ffmpeg,
            "-y",
            "-f",
            "lavfi",
            "-i",
            "testsrc=duration=1.8:size=480x270:rate=15",
            "-f",
            "lavfi",
            "-i",
            "sine=frequency=440:duration=1.8",
            "-c:v",
            "libx264",
            "-pix_fmt",
            "yuv420p",
            "-c:a",
            "aac",
            "-movflags",
            "+faststart",
            "-shortest",
            str(dest),
        ],
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
        check=True,
    )


def _pick_option(page, select_id: str, value: str) -> None:
    page.locator(f'[data-picker-trigger="{select_id}"]').click()
    pop = page.locator("#apPopover")
    pop.wait_for(state="visible")
    opt = pop.locator(f'.ap-popover-opt[data-value="{value}"]').first
    opt.click()
    try:
        pop.wait_for(state="detached", timeout=1500)
    except Exception:
        page.keyboard.press("Escape")


def main() -> None:
    SHOT_DIR.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory() as folder, patch.dict(
        os.environ,
        {
            "APLIOT_AGENT_MODE": "local",
            "DEEPSEEK_API_KEY": "sk-video-ui-dummy",
            "APLIOT_GROKBOT_ADAPTER": "",
            "APLIOT_CUA_DRIVER": "",
            "APLIOT_GROK_ROUTINES": "",
            "APLIOT_DISABLE_LARK_PROBE": "1",
            "APLIOT_CEO_LLM_PLAN": "0",
            "APLIOT_BROWSER_POOL_DIR": os.path.join(folder, "browser-pool"),
            "APLIOT_SKILLS_HOME": os.path.join(folder, "skills-home"),
        },
    ), sync_playwright() as p:
        sample_mp4 = Path(folder) / "demo_clip.mp4"
        _make_sample_mp4(sample_mp4)

        s = Store(folder)
        srv = ThreadingHTTPServer(("127.0.0.1", 0), handler(s))
        threading.Thread(target=srv.serve_forever, daemon=True).start()
        url = f"http://127.0.0.1:{srv.server_port}"
        browser = p.chromium.launch(channel="chrome", headless=True)
        errors: list[str] = []

        def assert_no_bare_select(page, label: str) -> None:
            bare = page.evaluate(
                """() => Array.from(document.querySelectorAll('select')).filter(s => {
                    const cs = getComputedStyle(s);
                    const r = s.getBoundingClientRect();
                    return cs.display !== 'none' && cs.visibility !== 'hidden' && parseFloat(cs.opacity) > 0.05 && r.width > 4 && r.height > 4;
                }).map(s => s.id || s.name || s.className)"""
            )
            assert not bare, f"Visible native <select> detected on {label}: {bare}"

        def wire_page(width: int, height: int, code: str):
            with s.tx() as db:
                db.execute("INSERT INTO meta VALUES(?,?)", ("pair:" + digest(code), now() + 900))
            ctx = browser.new_context(viewport={"width": width, "height": height})
            page = ctx.new_page()
            page.set_default_timeout(12000)
            page.add_init_script(
                "window.__cspViolations = [];"
                "document.addEventListener('securitypolicyviolation', e => window.__cspViolations.push(e.violatedDirective + ':' + e.blockedURI));"
            )
            page.on("pageerror", lambda e: errors.append(f"pageerror({width}): {e}"))
            page.on(
                "console",
                lambda m: errors.append(f"console({width}): {m.text}")
                if m.type == "error" or "Content Security Policy" in m.text
                else None,
            )
            page.goto(url + "/#pair=" + code)
            if width <= 760:
                page.locator(".mc-home-page, #agentInput").first.wait_for()
            else:
                page.locator("#officeCanvas, #agentInput").first.wait_for()
            return page

        try:
            desktop = wire_page(1440, 900, "desktop-vid-ui")
            mobile = wire_page(390, 844, "mobile-vid-ui")

            # 1) Navigate to Desktop Pixel Office & verify Office Omni Dock video upload + zero bare <select>
            if not desktop.locator("#officeCanvas").is_visible():
                office_tab = desktop.locator('[data-cmd="page"][data-key="office"], [data-cmd="mode"][data-key="office"]')
                if office_tab.count() > 0:
                    office_tab.first.click()
                    desktop.locator("#officeCanvas").wait_for(state="visible")
            desktop.locator("#officeOmniFile").wait_for(state="attached")
            assert_no_bare_select(desktop, "Desktop Office")
            with desktop.expect_response(lambda r: r.url.endswith("/api/office/upload") and r.request.method == "POST") as up_info:
                desktop.locator("#officeOmniFile").set_input_files(str(sample_mp4))
            up_resp = up_info.value
            assert up_resp.status == 200, f"Office video upload failed: {up_resp.status}"
            desktop.locator(".omni-att-item.is-video").wait_for(state="visible")
            assert desktop.locator('.omni-att-item.is-video [data-cmd="vidpreview"][data-key^="/api/office/upload/"]').count() == 1
            assert desktop.locator('.omni-att-item.is-video img[src$="?poster=1"]').count() == 1
            assert desktop.locator(".omni-att-item.is-video .att-video-play").is_visible()
            desktop.locator("[data-omni-rm]").first.click()
            desktop.locator(".omni-att-item.is-video").wait_for(state="detached")

            # 2) Switch Desktop back to Session / Agent Chat, switch to 'local', upload video twice (card + composer)
            if not desktop.locator("#agentInput").is_visible():
                sess_tab = desktop.locator('[data-cmd="page"][data-key="agent"], [data-cmd="mode"][data-key="session"]')
                if sess_tab.count() > 0:
                    sess_tab.first.click()
                if not desktop.locator("#agentInput").is_visible() and desktop.locator('.sb-newchat[data-cmd="newthread"]').count() > 0:
                    desktop.locator('.sb-newchat[data-cmd="newthread"]').first.click()
            desktop.locator("#agentInput").wait_for(state="visible")
            assert_no_bare_select(desktop, "Desktop Session")
            _pick_option(desktop, "agentExecAgent", "local")

            with desktop.expect_response(lambda r: r.url.endswith("/api/office/upload") and r.request.method == "POST") as ag_up:
                desktop.locator("#agentImageFile").set_input_files(str(sample_mp4))
            assert ag_up.value.status == 200
            desktop.locator(".composer-att-item.is-video").wait_for(state="visible")
            desktop.wait_for_function(
                """() => {
                    const img = document.querySelector('.composer-att-item.is-video img');
                    return !img || (img.complete && img.naturalWidth > 0 && img.getAttribute('src').startsWith('/api/office/upload/'));
                }"""
            )
            desktop.locator("#agentInput").fill("请查看这段演示视频的画面内容与时长")
            desktop.screenshot(path=str(SHOT_DIR / "00_desktop_light_video_composer.png"))
            desktop.locator("#agentSend").click()

            desktop.locator(".cf-user-att.is-video img.office-att-thumb").first.wait_for(state="visible")
            desktop.wait_for_function(
                """() => {
                    const img = document.querySelector('.cf-user-att.is-video img.office-att-thumb');
                    return !!(img && img.complete && img.naturalWidth > 0 && img.getAttribute('src').startsWith('/api/office/upload/'));
                }"""
            )
            dur_text = desktop.locator(".cf-user-att.is-video .att-video-dur").first.inner_text().strip()
            assert dur_text == "0:02", f"Expected duration badge 0:02, got {dur_text!r}"

            # Attach another video in active composer (supplement/followup/agent) so screenshot 1 captures both composer & sent card together
            active_file_input = desktop.locator("#sessionSupplementFile, #sessionFollowupFile, #agentImageFile").first
            active_file_input.wait_for(state="attached")
            with desktop.expect_response(lambda r: r.url.endswith("/api/office/upload") and r.request.method == "POST") as ag_up2:
                active_file_input.set_input_files(str(sample_mp4))
            assert ag_up2.value.status == 200
            desktop.locator(".composer-att-item.is-video").first.wait_for(state="visible")
            desktop.wait_for_timeout(200)
            desktop.screenshot(path=str(SHOT_DIR / "01_desktop_light_video_composer_and_card.png"))

            # 3) Click sent video card -> open Lightbox & verify real video decode + zero blob/data URLs
            desktop.locator(".cf-user-att.is-video").first.click()
            desktop.locator("#modal[open] .vid-lb-studio video.vid-lb-player").wait_for(state="visible")
            desktop.wait_for_function(
                """() => {
                    const v = document.querySelector('#modal[open] .vid-lb-player');
                    return v && v.readyState >= 1 && v.videoWidth > 0;
                }"""
            )
            vid_info = desktop.evaluate(
                """() => {
                    const v = document.querySelector('#modal[open] .vid-lb-player');
                    const err = document.querySelector('#modal[open] [data-vid-err]');
                    return {
                        src: v ? v.getAttribute('src') : '',
                        poster: v ? (v.getAttribute('poster') || '') : '',
                        readyState: v ? v.readyState : 0,
                        videoWidth: v ? v.videoWidth : 0,
                        videoHeight: v ? v.videoHeight : 0,
                        errHidden: err ? err.hidden : false,
                    };
                }"""
            )
            assert str(vid_info["src"]).startswith("/api/office/upload/"), vid_info
            assert not str(vid_info["src"]).startswith(("blob:", "data:")), vid_info
            assert str(vid_info["poster"]).endswith("?poster=1"), vid_info
            assert vid_info["videoWidth"] == 480 and vid_info["videoHeight"] == 270, vid_info
            assert vid_info["errHidden"] is True, vid_info
            desktop.wait_for_timeout(150)
            desktop.screenshot(path=str(SHOT_DIR / "02_desktop_video_lightbox.png"))

            desktop.locator('#modal [data-close-modal="1"]').click()
            desktop.locator("#modal[open]").wait_for(state="detached")

            # 4) Dark mode check & screenshot 3
            desktop.locator("#themeToggle").click()
            desktop.wait_for_function("() => document.documentElement.dataset.theme === 'dark'")
            desktop.wait_for_timeout(180)
            desktop.screenshot(path=str(SHOT_DIR / "03_desktop_dark_video_card.png"))

            # 5) Mobile Web (390x844) video upload check
            assert_no_bare_select(mobile, "Mobile Web")
            accept_attr = mobile.locator("#mcPhotoInput").get_attribute("accept") or ""
            assert "video/mp4" in accept_attr or ".mp4" in accept_attr, accept_attr
            with mobile.expect_response(lambda r: r.url.endswith("/api/office/upload") and r.request.method == "POST") as mob_up:
                mobile.locator("#mcPhotoInput").set_input_files(str(sample_mp4))
            assert mob_up.value.status == 200
            mobile.locator(".mc-att-item.is-video").wait_for(state="visible")
            mobile.wait_for_function(
                """() => {
                    const img = document.querySelector('.mc-att-item.is-video img');
                    return !img || (img.complete && img.naturalWidth > 0 && img.getAttribute('src').startsWith('/api/office/upload/'));
                }"""
            )
            overflow = mobile.evaluate("document.documentElement.scrollWidth <= window.innerWidth + 1")
            assert overflow, "Horizontal overflow on Mobile Web 390x844"
            mobile.wait_for_timeout(150)
            mobile.screenshot(path=str(SHOT_DIR / "04_mobile_web_390x844_video.png"))

            # Check Mobile Web video lightbox opens cleanly too
            mobile.locator(".mc-att-item.is-video .composer-att-preview").first.click()
            mobile.locator("#modal[open] .vid-lb-studio video.vid-lb-player").wait_for(state="visible")
            mobile.wait_for_function("() => { const v = document.querySelector('#modal[open] .vid-lb-player'); return v && v.readyState >= 1; }")
            mobile.locator('#modal [data-close-modal="1"]').click()

            # Check zero CSP violations across both pages
            for label, page in [("desktop", desktop), ("mobile", mobile)]:
                viol = page.evaluate("window.__cspViolations || []")
                assert not viol, f"CSP violations on {label}: {viol}"
            assert not errors, f"Console/Page errors: {errors}"
            print(f"OK video UI verification passed; 4 screenshots written to {SHOT_DIR}")
        except Exception:
            if errors:
                print("CAPTURED_ERRORS:", errors)
            try:
                for c_idx, ctx in enumerate(browser.contexts):
                    for p_idx, pg in enumerate(ctx.pages):
                        body_preview = pg.evaluate("document.body ? document.body.innerText.slice(0, 300) : 'no-body'")
                        print(f"CTX[{c_idx}] PAGE[{p_idx}] url={pg.url} body={body_preview!r}")
            except Exception as dbg_e:
                print("DEBUG_ERR:", dbg_e)
            raise
        finally:
            browser.close()
            srv.shutdown()
            srv.server_close()


if __name__ == "__main__":
    main()
