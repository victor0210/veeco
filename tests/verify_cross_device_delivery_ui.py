"""Optional real, headless Chrome playback and markdown rendering over isolated TLS peers."""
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
        tid=case.b_veeco_cid
        assert case.node_b.local_api("POST","/api/confirm",{"items":[{"id":tid,"version":1}]})[0]==200
        silence=io.BytesIO()
        with wave.open(silence,"wb") as stream:
            stream.setnchannels(1);stream.setsampwidth(2);stream.setframerate(16000)
            stream.writeframes(b"\0"*64000)
        with case.node_b.store.tx() as db:
            wav=artifacts.save_user_artifact(db,case.node_b.store.root,tid,"silence.wav",silence.getvalue())
            md=artifacts.save_user_artifact(db,case.node_b.store.root,tid,"board.md",b"# Synthetic result\n\nEvidence pending.\n")
        source=case.node_b.ident["device_id"]
        with sync_playwright() as p:
            browser=p.chromium.launch(channel="chrome",headless=True,args=["--autoplay-policy=no-user-gesture-required"])
            ctx=browser.new_context(viewport={"width":1440,"height":900},accept_downloads=True)
            ctx.add_cookies([{"name":"apliot","value":case.node_a.desktop_token,"url":case.node_a.local_url}])
            page=ctx.new_page()
            errors=[]
            page.on("pageerror",lambda err: errors.append(str(err)))
            page.goto(case.node_a.local_url)
            page.wait_for_function("() => typeof switchActivePeer==='function' && typeof data!=='undefined' && data && Array.isArray(data.tasks)",timeout=15000)
            started=time.monotonic()
            ready=page.evaluate("async peer => ({ok:await switchActivePeer(peer), activePeerId, loadedStatePeer})",source)
            assert ready["ok"] and ready["loadedStatePeer"]==source,ready
            mdstart=time.monotonic()
            page.evaluate("async id => await openArtifactPreviewModal(id)",md["id"])
            page.locator("dialog.art-modal[open] .art-md-wrap").get_by_text("Synthetic result",exact=True).wait_for(timeout=10000)
            assert page.locator("dialog.art-modal[open] .art-md-wrap").get_by_text("Evidence pending.",exact=True).count()==1
            mdms=(time.monotonic()-mdstart)*1000
            page.evaluate("close()")
            page.evaluate("async id => await openArtifactPreviewModal(id)",wav["id"])
            player=page.locator("dialog.art-modal[open] audio[controls]")
            player.wait_for(timeout=10000)
            assert "/api/peers/"+source+"/proxy/api/artifact/" in player.get_attribute("src")
            player.evaluate("el => el.play()")
            page.wait_for_function("() => document.querySelector('dialog.art-modal[open] audio')?.currentTime>0.15",timeout=10000)
            observed=player.evaluate("el => ({duration:el.duration,currentTime:el.currentTime,paused:el.paused,error:el.error?.code||0})")
            assert 1.9<observed["duration"]<2.1 and observed["currentTime"]>0.15 and not observed["error"],observed
            player.evaluate("el => {el.currentTime=1.4;}")
            page.wait_for_function("() => document.querySelector('dialog.art-modal[open] audio')?.currentTime>=1.4",timeout=10000)
            assert not errors,errors
            browser.close()
            print(json.dumps({"loopback_tls_real_browser":True,"markdown_ms":round(mdms,1),"total_ms":round((time.monotonic()-started)*1000,1),"playback":observed}))
    finally:
        case.tearDown();case.doCleanups()


if __name__=="__main__":
    main()
