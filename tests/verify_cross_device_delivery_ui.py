"""Real headless Chromium verification over dual loopback TLS peers.

Covers:
- Unbound-project remote Mini task: Markdown preview -> click relative `[试听](samples/silence.wav)`
  -> audio plays & seeks via peer proxy.
- Safe HTML comparison page: table + <details> expands + embedded <audio> plays & seeks inside
  <iframe sandbox=""> with mt+pmt scoped media tokens; <script>/onerror/external URL/cookie/storage
  probes remain completely blocked; Preview/Raw switcher toggles to highlighted HTML source.
"""
import io
import json
import time
import wave

from playwright.sync_api import sync_playwright
from workbench import artifacts
from tests.test_cross_device_delivery import CrossDeviceDelivery


def main():
    case = CrossDeviceDelivery(methodName="test_wav_audio_preview_and_range_local_and_remote")
    case.setUp()
    try:
        case.pair()
        tid = case.b_veeco_cid
        assert case.node_b.local_api("POST", "/api/confirm", {"items": [{"id": tid, "version": 1}]})[0] == 200
        silence = io.BytesIO()
        with wave.open(silence, "wb") as stream:
            stream.setnchannels(1)
            stream.setsampwidth(2)
            stream.setframerate(16000)
            stream.writeframes(b"\0" * 64000)  # 2s silence
        with case.node_b.store.tx() as db:
            db.execute("UPDATE line_contexts SET root_path='' WHERE line='veeco'")
            ws = artifacts.task_workspace(case.node_b.store.root, "veeco", tid)
            (ws / "samples").mkdir(parents=True, exist_ok=True)
            (ws / "samples" / "silence.wav").write_bytes(silence.getvalue())
            (ws / "report.md").write_text(
                "# Synthetic result\n\nEvidence pending.\n\n"
                "[试听样本](samples/silence.wav)\n\n"
                "[对照页](comparison.html)\n",
                encoding="utf-8",
            )
            html_doc = (
                "<!doctype html><html><head><meta charset='utf-8'>"
                "<style>body{color:#18181b} .evil{background:u/**/rl(https://evil.invalid/bg.png)}</style>"
                "</head><body>"
                "<h2>Comparison Table</h2>"
                "<table><tr><th>Model</th><th>Result</th></tr><tr><td>A</td><td>Pass</td></tr></table>"
                "<details><summary>Expand Notes</summary><p>Hidden detail text</p></details>"
                "<audio controls src='samples/silence.wav'></audio>"
                "<img src='https://evil.invalid/leak.png' onerror='window.__LEAK__=1'>"
                "<script>window.__XSS__=1;try{localStorage.setItem('x','1')}catch(e){}</script>"
                "</body></html>"
            )
            (ws / "comparison.html").write_text(html_doc, encoding="utf-8")
            items = artifacts.scan_and_sync_artifacts(db, case.node_b.store.root, "veeco", tid, round_no=1)
        by_rel = {it["rel_path"]: it for it in items}
        md = by_rel["report.md"]
        html_art = by_rel["comparison.html"]
        source = case.node_b.ident["device_id"]

        with sync_playwright() as p:
            browser = p.chromium.launch(
                channel="chrome",
                headless=True,
                args=["--autoplay-policy=no-user-gesture-required"],
            )
            ctx = browser.new_context(viewport={"width": 1440, "height": 900}, accept_downloads=True)
            ctx.add_cookies([{"name": "apliot", "value": case.node_a.desktop_token, "url": case.node_a.local_url}])
            page = ctx.new_page()
            errors = []
            blocked_external = []
            page.on("pageerror", lambda err: errors.append(str(err)))
            page.on("request", lambda req: blocked_external.append(req.url) if "evil.invalid" in req.url else None)

            page.goto(case.node_a.local_url)
            page.wait_for_function(
                "() => typeof switchActivePeer==='function' && typeof data!=='undefined' && data && Array.isArray(data.tasks)",
                timeout=15000,
            )
            started = time.monotonic()
            ready = page.evaluate(
                "async peer => ({ok:await switchActivePeer(peer), activePeerId, loadedStatePeer})",
                source,
            )
            assert ready["ok"] and ready["loadedStatePeer"] == source, ready

            # 1) Open report.md in modal and click relative [试听样本](samples/silence.wav)
            mdstart = time.monotonic()
            page.evaluate("async id => await openArtifactPreviewModal(id)", md["id"])
            page.locator("dialog.art-modal[open] .art-md-wrap").get_by_text("Synthetic result", exact=True).wait_for(timeout=10000)
            mdms = (time.monotonic() - mdstart) * 1000
            page.locator("dialog.art-modal[open] button[data-src-path='samples/silence.wav']").click()
            player = page.locator("dialog.art-modal[open] audio[controls]")
            player.wait_for(timeout=10000)
            assert "/api/peers/" + source + "/proxy/api/artifact/" in player.get_attribute("src")
            player.evaluate("el => el.play()")
            page.wait_for_function("() => document.querySelector('dialog.art-modal[open] audio')?.currentTime>0.15", timeout=10000)
            observed = player.evaluate("el => ({duration:el.duration,currentTime:el.currentTime,paused:el.paused,error:el.error?.code||0})")
            assert 1.9 < observed["duration"] < 2.1 and observed["currentTime"] > 0.15 and not observed["error"], observed
            player.evaluate("el => {el.currentTime=1.4;}")
            page.wait_for_function("() => document.querySelector('dialog.art-modal[open] audio')?.currentTime>=1.4", timeout=10000)

            # 2) Open comparison.html via modal -> sandboxed iframe table + details + audio playback/seek
            page.evaluate("close()")
            page.evaluate("async id => await openArtifactPreviewModal(id)", html_art["id"])
            iframe_loc = page.locator("dialog.art-modal[open] iframe.art-html-frame[sandbox='']")
            iframe_loc.wait_for(timeout=10000)
            fl = page.frame_locator("dialog.art-modal[open] iframe.art-html-frame")
            fl.get_by_text("Comparison Table", exact=True).wait_for(timeout=10000)
            fl.locator("details summary").click()
            fl.get_by_text("Hidden detail text", exact=True).wait_for(timeout=10000)
            iframe_audio = fl.locator("audio[controls]")
            iframe_audio.wait_for(timeout=10000)
            # Verify parent cannot access opaque-origin sandboxed iframe DOM
            opaque_ok = page.evaluate(
                """() => {
                    const fr = document.querySelector('dialog.art-modal[open] iframe.art-html-frame');
                    try { return fr?.contentDocument === null; } catch(e) { return true; }
                }"""
            )
            assert opaque_ok, "sandboxed iframe must remain opaque-origin isolated from parent"
            # Play/seek inside iframe via frame handle and verify JS/cookie/storage isolation
            target_frame = [f for f in page.frames if "html-preview" in f.url][0]
            play_err = target_frame.evaluate(
                """async () => {
                    const a = document.querySelector('audio');
                    try { await a.play(); return null; } catch (e) { return String(e); }
                }"""
            )
            if play_err:
                # Fallback: real mouse click on native audio play control (left side)
                box = iframe_audio.bounding_box()
                assert box, f"audio play rejected ({play_err}) and no bounding box"
                page.mouse.click(box["x"] + 20, box["y"] + box["height"] / 2)
            # Note: Playwright's frame.wait_for_function polls via rAF/timers which are blocked by sandbox="";
            # poll audio state directly via isolated evaluate calls instead.
            deadline = time.monotonic() + 10.0
            iframe_obs = None
            while time.monotonic() < deadline:
                iframe_obs = target_frame.evaluate(
                    """() => {
                        const a = document.querySelector('audio');
                        let cookieBlocked = false;
                        let storageBlocked = false;
                        try { void document.cookie; } catch (e) { cookieBlocked = true; }
                        try { localStorage.setItem('probe', '1'); } catch (e) { storageBlocked = true; }
                        return {
                            duration: a.duration,
                            currentTime: a.currentTime,
                            paused: a.paused,
                            xss: !!window.__XSS__,
                            leak: !!window.__LEAK__,
                            cookieBlocked,
                            storageBlocked,
                            error: a.error?.code || 0
                        };
                    }"""
                )
                if iframe_obs["currentTime"] > 0.15:
                    break
                time.sleep(0.1)
            assert iframe_obs and 1.9 < iframe_obs["duration"] < 2.1 and iframe_obs["currentTime"] > 0.15 and not iframe_obs["error"], iframe_obs
            assert not iframe_obs["xss"] and not iframe_obs["leak"], iframe_obs
            assert iframe_obs["cookieBlocked"] and iframe_obs["storageBlocked"], iframe_obs
            target_frame.evaluate("() => { document.querySelector('audio').currentTime = 1.4; }")
            seek_deadline = time.monotonic() + 10.0
            seek_ct = 0.0
            while time.monotonic() < seek_deadline:
                seek_ct = target_frame.evaluate("() => document.querySelector('audio')?.currentTime || 0")
                if seek_ct >= 1.4:
                    break
                time.sleep(0.1)
            assert seek_ct >= 1.4, f"audio seek failed: currentTime={seek_ct}"

            # 3) Toggle Raw source mode in modal
            page.locator("dialog.art-modal[open] button[data-modal-file-mode='raw']").click()
            page.locator("dialog.art-modal[open] .art-code-pre").wait_for(timeout=5000)
            assert "Comparison Table" in page.locator("dialog.art-modal[open] .art-code-pre").inner_text()

            assert not blocked_external, blocked_external
            assert not errors, errors
            browser.close()
            print(json.dumps({
                "loopback_tls_real_browser": True,
                "markdown_ms": round(mdms, 1),
                "total_ms": round((time.monotonic() - started) * 1000, 1),
                "playback": observed,
                "iframe_playback": iframe_obs,
                "blocked_external_requests": len(blocked_external),
            }))
    finally:
        case.tearDown()
        case.doCleanups()


if __name__ == "__main__":
    main()
