"""Orthogonal offline tests (E01-E14) for Vixi multimodal chat routing and uncapped routing images."""
from __future__ import annotations

import base64
import io
import json
import os
from pathlib import Path
import struct
import tempfile
import unittest
from unittest.mock import Mock, patch
import zlib

from workbench import (
    acp_client,
    agent_core,
    bot_hub,
    codex_client,
    composer_models,
    line_context,
    line_routing,
    providers,
    secretary_pulse,
    uploads,
)
from workbench.store import Problem, Store


def _make_png(width: int = 1, height: int = 1, rgb: tuple[int, int, int] = (255, 0, 0), tag: bytes = b"") -> bytes:
    """Build a valid minimal PNG with a distinct pixel/comment chunk so each image has unique bytes."""
    def _chunk(ctype: bytes, data: bytes) -> bytes:
        crc = zlib.crc32(ctype + data) & 0xFFFFFFFF
        return struct.pack(">I", len(data)) + ctype + data + struct.pack(">I", crc)

    raw_row = b"\x00" + bytes(rgb) * width
    idat = zlib.compress(raw_row * height)
    parts = [
        b"\x89PNG\r\n\x1a\n",
        _chunk(b"IHDR", struct.pack(">IIBBBBB", width, height, 8, 2, 0, 0, 0)),
        _chunk(b"IDAT", idat),
    ]
    if tag:
        parts.append(_chunk(b"tEXt", b"tag\x00" + tag))
    parts.append(_chunk(b"IEND", b""))
    return b"".join(parts)


_GIF_1X1 = (
    b"GIF89a\x01\x00\x01\x00\x80\x00\x00\x00\x00\x00\xff\xff\xff!\xf9\x04\x01\x00\x00\x00\x00,"
    b"\x00\x00\x00\x00\x01\x00\x01\x00\x00\x02\x02D\x01\x00;"
)

_ROUTE_JSON = json.dumps({
    "line": "line_alpha",
    "confidence": 0.92,
    "reason": "红框命中 Alpha",
    "flow": "build",
    "tier": "L1",
    "domain": "code",
}, ensure_ascii=False)


class VixiMultimodalRoutingTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name) / "data"
        self.root.mkdir(parents=True, exist_ok=True)
        self.home = Path(tmp.name) / "home"
        self.home.mkdir(parents=True, exist_ok=True)
        self.store = Store(self.root)
        self.repo_a = Path(tmp.name) / "alpha"
        self.repo_b = Path(tmp.name) / "beta"
        self.repo_a.mkdir()
        self.repo_b.mkdir()
        (self.repo_a / "app.py").write_text("alpha = 1\n", encoding="utf-8")
        (self.repo_b / "app.py").write_text("beta = 1\n", encoding="utf-8")
        with self.store.tx() as db:
            bot_hub.update_config(db, {"approval_mode": "review"})
            for lid, name, rdir in (("line_alpha", "Alpha", self.repo_a), ("line_beta", "Beta", self.repo_b)):
                db.execute("INSERT OR IGNORE INTO lines(id,name) VALUES(?,?)", (lid, name))
                line_context.save_line_context(db, {"line": lid, "root_path": str(rdir)})
                composer_models.save_project(db, lid, "execute", {"agent": "codex", "params": {"model": f"{lid}-m"}})
        self.enterContext(patch.dict(os.environ, {
            "HOME": str(self.home),
            "CODEX_HOME": str(self.home),
            "APLIOT_AGENT_MODE": "auto",
            "APLIOT_DISABLE_LARK_PROBE": "1",
            "APLIOT_DISABLE_REMOTE_ACCESS": "1",
            "PATH": "",
        }, clear=True))
        self.enterContext(patch.object(line_routing, "_OCR_CACHE", {}))
        self.enterContext(patch.object(line_routing, "_IMAGE_ENCODE_CACHE", {}))
        self.enterContext(patch.object(line_routing, "_LLM_ROUTE_CACHE", {}))
        self.enterContext(patch.object(line_routing, "_TESSERACT_LANGS_CACHE", {}))
        line_routing.invalidate_cache()
        self.clock = 1000.0
        for mod in (secretary_pulse, providers, codex_client, acp_client, line_routing):
            self.enterContext(patch.object(mod, "time", monotonic=lambda: self.clock))
        self.enterContext(patch("subprocess.Popen", side_effect=AssertionError("unexpected Popen")))
        self.enterContext(patch("urllib.request.urlopen", side_effect=AssertionError("unexpected network")))

    def _upload_pngs(self, count: int, *, line: str = "personal", prefix: str = "shot") -> tuple[list[str], list[str]]:
        ids: list[str] = []
        paths: list[str] = []
        with self.store.tx() as db:
            for idx in range(count):
                raw = _make_png(rgb=(idx * 30 % 255, 40, 200), tag=f"{prefix}-{idx}".encode("ascii"))
                up = uploads.save_upload_bytes(db, self.store.root, line, raw, f"{prefix}_{idx + 1}.png")
                ids.append(up["id"])
                fpath, _, _ = uploads.load_upload_path(db, self.store.root, up["id"])
                paths.append(str(fpath))
        return ids, paths

    # ── E01: line_routing resolves and forwards all 5 images in order ──
    def test_e01_line_routing_uncapped_five_images_all_engines(self):
        self.assertFalse(hasattr(line_routing, "_MAX_OCR_IMAGES"))
        ids, paths = self._upload_pngs(5)
        with self.store.read() as db:
            resolved_paths, resolved_names = line_routing.resolve_attachment_image_paths(db, ids, store_root=self.store.root)
        self.assertEqual(resolved_paths, paths)
        self.assertEqual(len(resolved_names), 5)

        expected_b64 = [base64.b64encode(Path(p).read_bytes()).decode("ascii") for p in paths]
        catalog = [{"id": "line_alpha", "name": "Alpha"}, {"id": "line_beta", "name": "Beta"}]
        valid = {"line_alpha", "line_beta", "personal"}

        # cli_runner_fn
        seen_cli: list[dict] = []
        def _cli_hook(req: dict):
            seen_cli.append(req)
            return {"text": _ROUTE_JSON, "mode": "vision"}

        res_cli = line_routing.analyze_line_routing_outside_tx(
            self.store, "看看这五张图红框", attachment_ids=ids, allow_llm=True,
            cli_runner_fn=_cli_hook, allow_ocr=False,
        )
        self.assertEqual(seen_cli[0]["image_paths"], paths)
        self.assertTrue(res_cli["vision_used"])

        # API chat_fn
        seen_api: list[dict] = []
        def _api_hook(payload: dict):
            seen_api.append(payload)
            return {"choices": [{"message": {"content": _ROUTE_JSON}}]}

        line_routing._LLM_ROUTE_CACHE.clear()
        line_routing._run_llm_line_routing(
            user_text="看图", ocr_text="", image_paths=paths, catalog=catalog, valid_line_ids=valid,
            engine_spec={"kind": "api", "agent": "model:openai", "model": "gpt-4o", "provider_cfg": {}, "supports_vision": True},
            chat_fn=_api_hook,
        )
        img_urls = [p["image_url"]["url"] for p in seen_api[0]["messages"][1]["content"] if p.get("type") == "image_url"]
        self.assertEqual([u.split(",", 1)[1] for u in img_urls], expected_b64)

        # antigravity ACP
        with patch.object(acp_client, "is_agy_acp_enabled", return_value=True), \
             patch.object(acp_client, "run_agy_acp_turn", return_value={"text": _ROUTE_JSON, "model": "gemini-4-hydrogen-low"}) as m_acp:
            parsed, mode, _ = line_routing._run_cli_line_routing(
                engine_spec={"kind": "cli", "cli_id": "antigravity", "bin": "/bin/agy", "model": "gemini-4-neon-low", "store_root": str(self.root)},
                sys_prompt="s", user_prompt="u", image_paths=paths,
            )
            self.assertEqual(mode, "vision")
            self.assertEqual([b["data"] for b in m_acp.call_args.kwargs["image_blocks"]], expected_b64)

        # codex app-server
        with patch.object(codex_client, "prepare_persistent_codex_home", return_value=str(self.home)), \
             patch.object(codex_client, "is_enabled", return_value=True), \
             patch.object(codex_client, "supports_app_server", return_value=True), \
             patch.object(codex_client, "run_codex_app_server_turn", return_value={"text": _ROUTE_JSON, "model": "gpt-5"}) as m_cdx:
            parsed, mode, _ = line_routing._run_cli_line_routing(
                engine_spec={"kind": "cli", "cli_id": "codex", "bin": "/bin/codex", "model": "gpt-5", "store_root": str(self.root)},
                sys_prompt="s", user_prompt="u", image_paths=paths,
            )
            self.assertEqual(mode, "vision")
            self.assertEqual(m_cdx.call_args.kwargs["image_paths"], paths)

        # claude stream-json
        ok_ndjson = json.dumps({"type": "result", "subtype": "success", "result": _ROUTE_JSON}) + "\n"
        with patch("subprocess.run", return_value=Mock(returncode=0, stdout=ok_ndjson, stderr="")) as m_run:
            parsed, mode, _ = line_routing._run_cli_line_routing(
                engine_spec={"kind": "cli", "cli_id": "claude", "bin": "/bin/claude", "model": "claude-sonnet-4-6", "store_root": str(self.root)},
                sys_prompt="s", user_prompt="u", image_paths=paths,
            )
            self.assertEqual(mode, "vision")
            sent = json.loads(m_run.call_args.kwargs["input"])
            sent_imgs = [b for b in sent["message"]["content"] if b.get("type") == "image"]
            self.assertEqual([b["source"]["data"] for b in sent_imgs], expected_b64)

    # ── E02: OCR uncapped, timeout scaling, shared deadline, no cache on timeout ──
    def test_e02_ocr_uncapped_shared_deadline_and_no_timeout_cache(self):
        _, paths = self._upload_pngs(5, prefix="ocr")
        seen_av_timeouts: list[float] = []

        def _fake_av(p_list, timeout_sec=4.5):
            seen_av_timeouts.append(timeout_sec)
            return ([f"MARK_{i}_END " + ("x" * 900) for i in range(len(p_list))], "apple_vision")

        with patch.object(line_routing, "_ocr_images_apple_vision", side_effect=_fake_av):
            res3 = line_routing.extract_image_ocr_text(paths[:3])
            self.assertEqual(res3["image_count"], 3)
            self.assertAlmostEqual(seen_av_timeouts[-1], 4.5)

            line_routing._OCR_CACHE.clear()
            res5 = line_routing.extract_image_ocr_text(paths)
            self.assertEqual(res5["image_count"], 5)
            self.assertGreater(seen_av_timeouts[-1], 4.5)
            self.assertLessEqual(seen_av_timeouts[-1], 15.0)
            self.assertLessEqual(len(res5["text"]), line_routing._MAX_OCR_CHARS_TOTAL)
            self.assertIn("MARK_4_END", res5["text"])

            line_routing._OCR_CACHE.clear()
            line_routing.extract_image_ocr_text(paths, timeout_sec=3.2)
            self.assertAlmostEqual(seen_av_timeouts[-1], 3.2)

        # Shared deadline: Apple Vision burns full budget -> tesseract skipped, nothing cached
        line_routing._OCR_CACHE.clear()
        def _slow_av(p_list, timeout_sec=4.5):
            self.clock += timeout_sec
            return (["" for _ in p_list], "none")

        with patch.object(line_routing, "_ocr_images_apple_vision", side_effect=_slow_av), \
             patch.object(line_routing, "_ocr_images_tesseract") as m_tess:
            res_to = line_routing.extract_image_ocr_text(paths)
            self.assertEqual(res_to["engine"], "none")
            m_tess.assert_not_called()
            self.assertEqual(len(line_routing._OCR_CACHE), 0)

        # Tesseract language probe respects remaining shared budget
        line_routing._OCR_CACHE.clear()
        def _partial_av(p_list, timeout_sec=4.5):
            self.clock += timeout_sec - 0.8
            return (["" for _ in p_list], "none")

        with patch.object(line_routing, "_ocr_images_apple_vision", side_effect=_partial_av), \
             patch("shutil.which", return_value="/usr/bin/tesseract"), \
             patch.object(line_routing, "_list_tesseract_languages", return_value=["eng"]) as m_langs, \
             patch("subprocess.run", return_value=Mock(returncode=0, stdout="ok")) as m_trun:
            line_routing.extract_image_ocr_text(paths[:1], timeout_sec=4.5)
            self.assertLessEqual(m_langs.call_args.kwargs["timeout_sec"], 0.81)
            self.assertLessEqual(m_trun.call_args.kwargs["timeout"], 0.81)

    # ── E03: Cache key includes 3rd+ image ──
    def test_e03_cache_key_includes_third_image(self):
        _, paths = self._upload_pngs(4, prefix="ck")
        catalog = [{"id": "line_alpha", "name": "Alpha"}]
        spec = {"kind": "api", "agent": "model:openai", "model": "gpt-4o", "provider_cfg": {}, "supports_vision": True}
        calls = 0
        def _chat(_payload):
            nonlocal calls
            calls += 1
            return {"choices": [{"message": {"content": _ROUTE_JSON}}]}

        line_routing._run_llm_line_routing(user_text="t", ocr_text="", image_paths=paths[:3], catalog=catalog, valid_line_ids={"line_alpha"}, engine_spec=spec, chat_fn=_chat)
        line_routing._run_llm_line_routing(user_text="t", ocr_text="", image_paths=paths[:3], catalog=catalog, valid_line_ids={"line_alpha"}, engine_spec=spec, chat_fn=_chat)
        self.assertEqual(calls, 1)
        # Swap 3rd image
        line_routing._run_llm_line_routing(user_text="t", ocr_text="", image_paths=[paths[0], paths[1], paths[3]], catalog=catalog, valid_line_ids={"line_alpha"}, engine_spec=spec, chat_fn=_chat)
        self.assertEqual(calls, 2)

    # ── E04: secretary_pulse 5 images across API / Antigravity / Codex / Claude (incl. GIF mime) ──
    def test_e04_secretary_pulse_five_images_all_engines(self):
        _, png_paths = self._upload_pngs(4, prefix="sp")
        gif_path = self.root / "anim.gif"
        gif_path.write_bytes(_GIF_1X1)
        paths = [*png_paths, str(gif_path)]
        expected_b64 = [base64.b64encode(Path(p).read_bytes()).decode("ascii") for p in paths]

        # API
        api_spec = {"kind": "api", "agent": "model:openai", "model": "gpt-4o", "provider_cfg": {"key_optional": True, "base_url": "https://example.invalid"}, "supports_vision": True}
        with patch.object(line_routing, "_resolve_routing_engine", return_value=api_spec), \
             patch.object(providers, "call_provider_chat", return_value={"choices": [{"message": {"content": "ok"}}]}) as m_api:
            out = secretary_pulse.run_cli_light_qa_turn(self.store, user_text="q", cli_agent="model:openai", image_paths=paths)
            self.assertEqual(out[0], "ok")
            urls = [p["image_url"]["url"] for p in m_api.call_args.args[1]["messages"][-1]["content"] if p.get("type") == "image_url"]
            self.assertEqual([u.split(",", 1)[1] for u in urls], expected_b64)
            self.assertTrue(urls[-1].startswith("data:image/gif;base64,"))

        # Antigravity
        agy_spec = {"kind": "cli", "cli_id": "antigravity", "bin": "/bin/agy", "model": "gemini-4-neon-low", "supports_vision": True}
        with patch.object(line_routing, "_resolve_routing_engine", return_value=agy_spec), \
             patch.object(acp_client, "is_agy_acp_enabled", return_value=True), \
             patch.object(acp_client, "run_agy_acp_turn", return_value={"text": "ok", "model": "gemini-4-hydrogen-low", "stop_reason": "end_turn"}) as m_acp:
            out = secretary_pulse.run_cli_light_qa_turn(self.store, user_text="q", cli_agent="antigravity", image_paths=paths)
            self.assertEqual(out[0], "ok")
            blks = m_acp.call_args.kwargs["image_blocks"]
            self.assertEqual([b["data"] for b in blks], expected_b64)
            self.assertEqual(blks[-1]["mimeType"], "image/gif")

        # Codex app-server & exec fallback
        cdx_spec = {"kind": "cli", "cli_id": "codex", "bin": "/bin/codex", "model": "gpt-5", "supports_vision": True}
        with patch.object(line_routing, "_resolve_routing_engine", return_value=cdx_spec), \
             patch.object(codex_client, "prepare_persistent_codex_home", return_value=str(self.home)), \
             patch.object(codex_client, "is_enabled", return_value=True), \
             patch.object(codex_client, "supports_app_server", return_value=True), \
             patch.object(codex_client, "run_codex_app_server_turn", return_value={"text": "ok", "model": "gpt-5"}) as m_cdx:
            out = secretary_pulse.run_cli_light_qa_turn(self.store, user_text="q", cli_agent="codex", image_paths=paths)
            self.assertEqual(out[0], "ok")
            self.assertEqual(m_cdx.call_args.kwargs["image_paths"], paths)

        with patch.object(line_routing, "_resolve_routing_engine", return_value=cdx_spec), \
             patch.object(codex_client, "prepare_persistent_codex_home", return_value=str(self.home)), \
             patch.object(codex_client, "is_enabled", return_value=False), \
             patch("subprocess.run", return_value=Mock(returncode=0, stdout="ok-exec", stderr="")) as m_exec:
            out = secretary_pulse.run_cli_light_qa_turn(self.store, user_text="q", cli_agent="codex", image_paths=paths)
            self.assertEqual(out[0], "ok-exec")
            cmd = m_exec.call_args.args[0]
            i_args = [cmd[idx + 1] for idx, tok in enumerate(cmd) if tok == "-i"]
            self.assertEqual(i_args, paths)

        # Claude stream-json
        cld_spec = {"kind": "cli", "cli_id": "claude", "bin": "/bin/claude", "model": "claude-sonnet-4-6", "supports_vision": True}
        ok_ndjson = json.dumps({"type": "result", "subtype": "success", "result": "ok-claude"}) + "\n"
        with patch.object(line_routing, "_resolve_routing_engine", return_value=cld_spec), \
             patch("subprocess.run", return_value=Mock(returncode=0, stdout=ok_ndjson, stderr="")) as m_cld:
            out = secretary_pulse.run_cli_light_qa_turn(self.store, user_text="q", cli_agent="claude", image_paths=paths)
            self.assertEqual(out, ("ok-claude", "cli-light:claude", "claude-sonnet-4-6"))
            cmd = m_cld.call_args.args[0]
            for flag in ("--input-format", "stream-json", "--output-format", "--verbose", "--setting-sources", "user", "--tools", ""):
                self.assertIn(flag, cmd)
            raw_in = m_cld.call_args.kwargs["input"]
            self.assertTrue(raw_in.endswith("\n"))
            parsed_in = json.loads(raw_in)
            content = parsed_in["message"]["content"]
            self.assertEqual(content[0]["type"], "text")
            imgs = content[1:]
            self.assertEqual([b["source"]["data"] for b in imgs], expected_b64)
            self.assertEqual(imgs[-1]["source"]["media_type"], "image/gif")

    # ── E05a & E05b: Claude --effort retry & result-event termination contract ──
    def test_e05_claude_effort_retry_and_result_contract(self):
        _, paths = self._upload_pngs(1, prefix="e05")
        cld_spec = {"kind": "cli", "cli_id": "claude", "bin": "/bin/claude", "model": "claude-sonnet-4-6", "supports_vision": True}
        ok_ndjson = json.dumps({"type": "result", "subtype": "success", "result": "ok-retry"}) + "\n"

        # Positive: stderr unknown option --effort with empty stdout retries once without --effort
        calls: list[list[str]] = []
        def _retry_once(cmd, **kw):
            calls.append(cmd)
            if len(calls) == 1:
                self.clock += 1.0
                return Mock(returncode=2, stdout="", stderr="error: unknown option '--effort'")
            self.assertAlmostEqual(kw["timeout"], 5.0)
            return Mock(returncode=0, stdout=ok_ndjson, stderr="")

        with patch.object(line_routing, "_resolve_routing_engine", return_value=cld_spec), \
             patch("subprocess.run", side_effect=_retry_once):
            out = secretary_pulse.run_cli_light_qa_turn(self.store, user_text="q", cli_agent="claude", image_paths=paths, timeout_sec=6.0)
            self.assertEqual(out[0], "ok-retry")
            self.assertEqual(len(calls), 2)
            self.assertIn("--effort", calls[0])
            self.assertNotIn("--effort", calls[1])

        # Negative retry cases: must NOT retry
        bad_cases = [
            ("started_system", json.dumps({"type": "system"}) + "\n", "error: unknown option '--effort'"),
            ("started_assistant", json.dumps({"type": "assistant", "message": {"content": []}}) + "\n", "error: unknown option '--effort'"),
            ("started_rate_limit", json.dumps({"type": "rate_limit_event"}) + "\n", "error: unknown option '--effort'"),
            ("runtime_effort_msg", "", "rate limit exceeded for high effort tier"),
            ("stdout_only_effort", "error: unknown option '--effort'", ""),
        ]
        for label, out_s, err_s in bad_cases:
            with self.subTest(label=label), \
                 patch.object(line_routing, "_resolve_routing_engine", return_value=cld_spec), \
                 patch("subprocess.run", return_value=Mock(returncode=1, stdout=out_s, stderr=err_s)) as m_run:
                res = secretary_pulse.run_cli_light_qa_turn(self.store, user_text="q", cli_agent="claude", image_paths=paths, timeout_sec=6.0)
                self.assertIsNone(res)
                self.assertEqual(m_run.call_count, 1)

        # Assistant-only without result: accepted in line_routing (require_result=False), rejected in secretary_pulse
        asst_only = json.dumps({"type": "assistant", "message": {"content": [{"type": "text", "text": _ROUTE_JSON}]}}) + "\n"
        self.assertEqual(line_routing._parse_claude_stream_json_text(asst_only, require_result=False), _ROUTE_JSON)
        self.assertEqual(line_routing._parse_claude_stream_json_text(asst_only, require_result=True), "")
        with patch.object(line_routing, "_resolve_routing_engine", return_value=cld_spec), \
             patch("subprocess.run", return_value=Mock(returncode=0, stdout=asst_only, stderr="")):
            self.assertIsNone(secretary_pulse.run_cli_light_qa_turn(self.store, user_text="q", cli_agent="claude", image_paths=paths))

    # ── E07: cli_runner_fn signature-aware image_paths forwarding ──
    def test_e07_cli_runner_fn_forwarding(self):
        _, paths = self._upload_pngs(2, prefix="e07")
        seen: list[list[str]] = []
        def _kw_runner(**kw):
            seen.append(kw.get("image_paths"))
            return "ok"
        out = secretary_pulse.run_cli_light_qa_turn(self.store, user_text="q", cli_agent="codex", image_paths=paths, cli_runner_fn=_kw_runner)
        self.assertEqual(out[0], "ok")
        self.assertEqual(seen[0], paths)

        # Fixed-signature runner without image_paths must not raise TypeError
        def _fixed_runner(prompt, user_text, engine_spec, cli_agent):
            return "ok-fixed"
        out2 = secretary_pulse.run_cli_light_qa_turn(self.store, user_text="q", cli_agent="codex", image_paths=paths, cli_runner_fn=_fixed_runner)
        self.assertEqual(out2[0], "ok-fixed")

    # ── E08 & E09: Claude strict no-downgrade, error events, timeout ──
    def test_e08_e09_claude_no_downgrade_and_error_events(self):
        _, paths = self._upload_pngs(1, prefix="e08")
        missing = str(self.root / "missing.png")
        cld_spec = {"kind": "cli", "cli_id": "claude", "bin": "/bin/claude", "model": "claude-sonnet-4-6", "supports_vision": True}

        with patch.object(line_routing, "_resolve_routing_engine", return_value=cld_spec), \
             patch("subprocess.run") as m_run:
            self.assertIsNone(secretary_pulse.run_cli_light_qa_turn(self.store, user_text="q", cli_agent="claude", image_paths=[paths[0], missing]))
            m_run.assert_not_called()

        err_streams = [
            json.dumps({"type": "error", "error": "boom"}) + "\n",
            json.dumps({"type": "result", "is_error": True, "result": "failed"}) + "\n",
            json.dumps({"type": "result", "subtype": "cancelled", "result": "partial"}) + "\n",
            json.dumps({"type": "result", "subtype": "interrupted", "result": "partial"}) + "\n",
            json.dumps({"type": "result", "subtype": "error_max_turns", "result": "partial"}) + "\n",
        ]
        for stream in err_streams:
            with patch.object(line_routing, "_resolve_routing_engine", return_value=cld_spec), \
                 patch("subprocess.run", return_value=Mock(returncode=0, stdout=stream, stderr="")) as m_run:
                self.assertIsNone(secretary_pulse.run_cli_light_qa_turn(self.store, user_text="q", cli_agent="claude", image_paths=paths))
                self.assertEqual(m_run.call_count, 1)

        # Timeout marks timeout status, does not retry, does not downgrade to text
        import subprocess as _sp
        with patch.object(line_routing, "_resolve_routing_engine", return_value=cld_spec), \
             patch("subprocess.run", side_effect=_sp.TimeoutExpired(cmd="claude", timeout=2.0)) as m_run:
            self.assertIsNone(secretary_pulse.run_cli_light_qa_turn(self.store, user_text="q", cli_agent="claude", image_paths=paths, timeout_sec=2.0))
            self.assertEqual(m_run.call_count, 1)
            self.assertEqual(secretary_pulse.consume_last_call_status(), "timeout")

    # ── E10: Encoding & subprocess deadline guards + no timeout reset in line_routing ──
    def test_e10_deadline_guards_and_no_timeout_reset(self):
        _, paths = self._upload_pngs(3, prefix="e10")
        cld_spec = {"kind": "cli", "cli_id": "claude", "bin": "/bin/claude", "model": "claude-sonnet-4-6", "supports_vision": True}

        # Expired mid-encoding in secretary_pulse -> aborts immediately without launching subprocess
        def _slow_enc(*args, **kwargs):
            self.clock += 5.0
            raise TimeoutError("encoding expired")

        with patch.object(line_routing, "_resolve_routing_engine", return_value=cld_spec), \
             patch.object(line_routing, "_encode_image_raw_for_multimodal", side_effect=_slow_enc), \
             patch("subprocess.run") as m_run:
            self.assertIsNone(secretary_pulse.run_cli_light_qa_turn(self.store, user_text="q", cli_agent="claude", image_paths=paths, timeout_sec=4.0))
            m_run.assert_not_called()
            self.assertEqual(secretary_pulse.consume_last_call_status(), "timeout")

        # line_routing: encoding burns budget -> does NOT reset to full timeout_sec
        def _burn_prepare(ip, cache_dir, **kw):
            self.clock += 20.0
            if kw.get("deadline") is not None and self.clock >= kw["deadline"]:
                raise TimeoutError("expired")
            return ip

        with patch.object(line_routing, "_prepare_image_path_for_cli", side_effect=_burn_prepare), \
             patch.object(acp_client, "is_agy_acp_enabled", return_value=True), \
             patch.object(acp_client, "run_agy_acp_turn") as m_acp, \
             patch("subprocess.run") as m_run:
            parsed, mode, _ = line_routing._run_cli_line_routing(
                engine_spec={"kind": "cli", "cli_id": "antigravity", "bin": "/bin/agy", "model": "m", "store_root": str(self.root)},
                sys_prompt="s", user_prompt="u", image_paths=paths, timeout_sec=10.0,
            )
            self.assertIsNone(parsed)
            m_acp.assert_not_called()
            m_run.assert_not_called()

    # ── E11: API / Antigravity / Codex completeness (0-byte, >4MB non-macOS, non-vision API ok) ──
    def test_e11_completeness_zero_byte_and_oversize_and_non_vision_api(self):
        zero_p = self.root / "zero.png"
        zero_p.write_bytes(b"")
        big_p = self.root / "big.png"
        big_p.write_bytes(_make_png() + b"\x00" * (4 * 1024 * 1024 + 16))
        _, ok_paths = self._upload_pngs(1, prefix="e11")

        # Antigravity & Codex reject 0-byte
        agy_spec = {"kind": "cli", "cli_id": "antigravity", "bin": "/bin/agy", "model": "m", "supports_vision": True}
        with patch.object(line_routing, "_resolve_routing_engine", return_value=agy_spec), \
             patch.object(acp_client, "run_agy_acp_turn") as m_acp:
            self.assertIsNone(secretary_pulse.run_cli_light_qa_turn(self.store, user_text="q", cli_agent="antigravity", image_paths=[str(zero_p)]))
            m_acp.assert_not_called()

        cdx_spec = {"kind": "cli", "cli_id": "codex", "bin": "/bin/codex", "model": "m", "supports_vision": True}
        with patch.object(line_routing, "_resolve_routing_engine", return_value=cdx_spec), \
             patch.object(codex_client, "prepare_persistent_codex_home", return_value=str(self.home)), \
             patch.object(codex_client, "run_codex_app_server_turn") as m_cdx, \
             patch("subprocess.run") as m_run:
            self.assertIsNone(secretary_pulse.run_cli_light_qa_turn(self.store, user_text="q", cli_agent="codex", image_paths=[str(zero_p)]))
            m_cdx.assert_not_called()
            m_run.assert_not_called()

        # Non-macOS >4MB rejected by vision API & antigravity
        api_spec = {"kind": "api", "agent": "model:openai", "model": "gpt-4o", "provider_cfg": {}, "supports_vision": True}
        with patch.object(line_routing.sys, "platform", "linux"), \
             patch.object(line_routing, "_resolve_routing_engine", return_value=api_spec), \
             patch.object(providers, "call_provider_chat") as m_api:
            self.assertIsNone(secretary_pulse.run_cli_light_qa_turn(self.store, user_text="q", cli_agent="model:openai", image_paths=[str(big_p)]))
            m_api.assert_not_called()

        # Non-vision API (supports_vision=False) still proceeds text-only
        nv_spec = {"kind": "api", "agent": "model:deepseek", "model": "deepseek-chat", "provider_cfg": {}, "supports_vision": False}
        with patch.object(line_routing, "_resolve_routing_engine", return_value=nv_spec), \
             patch.object(providers, "call_provider_chat", return_value={"choices": [{"message": {"content": "ok-text"}}]}) as m_nv:
            out = secretary_pulse.run_cli_light_qa_turn(self.store, user_text="q", cli_agent="model:deepseek", image_paths=[str(big_p)])
            self.assertEqual(out[0], "ok-text")
            self.assertIsInstance(m_nv.call_args.args[1]["messages"][-1]["content"], str)

        # .img_cache reuse updates mime to image/jpeg when prepared as .jpg
        cache_dir = self.root / ".veeco_router_cwd"
        cache_dir.mkdir(parents=True, exist_ok=True)
        fake_jpg = cache_dir / "cached.jpg"
        fake_jpg.write_bytes(b"\xff\xd8\xff\xd9")
        with patch.object(line_routing, "_prepare_image_path_for_cli", return_value=str(fake_jpg)):
            enc = line_routing._encode_image_raw_for_multimodal(ok_paths[0], cache_dir=cache_dir)
            self.assertIsNotNone(enc)
            self.assertEqual(enc[0], "image/jpeg")

    # ── E13: Upload cap 12 untouched ──
    def test_e13_upload_cap_twelve_untouched(self):
        self.assertEqual(uploads.MAX_ATTACHMENTS, 12)
        ids, _ = self._upload_pngs(13, prefix="u13")
        with self.store.read() as db:
            with self.assertRaises(Problem):
                uploads.resolve_chat_attachments(db, "personal", ids, self.store.root)

    # ── E14: Claude text-only unchanged when image_paths empty ──
    def test_e14_claude_text_only_unchanged(self):
        cld_spec = {"kind": "cli", "cli_id": "claude", "bin": "/bin/claude", "model": "claude-sonnet-4-6", "supports_vision": True}
        with patch.object(line_routing, "_resolve_routing_engine", return_value=cld_spec), \
             patch("subprocess.run", return_value=Mock(returncode=0, stdout="plain-ok", stderr="")) as m_run:
            out = secretary_pulse.run_cli_light_qa_turn(self.store, user_text="hello", cli_agent="claude")
            self.assertEqual(out, ("plain-ok", "cli-light:claude", "claude-sonnet-4-6"))
            cmd = m_run.call_args.args[0]
            self.assertIn("--output-format", cmd)
            self.assertIn("text", cmd)
            self.assertNotIn("--input-format", cmd)
            self.assertIn("--setting-sources", cmd)
            self.assertIn("user", cmd)

    # ── E06a/E06b/E12: Harness 5-image OCR/ask, select->inspect_project resume, cross-line 4th image ──
    def test_e06_e12_harness_multi_image_and_resume_and_conflict(self):
        with self.store.tx() as db:
            tid = bot_hub.ensure_bot_thread(db, store_root=self.store.root)["id"]
        ids5, paths5 = self._upload_pngs(5, prefix="h5")
        seen_ocr_batches: list[list[str]] = []
        seen_ask_images: list[list[str]] = []

        def _fake_ocr(p_list, **kw):
            seen_ocr_batches.append(list(p_list))
            return {"text": "Alpha 按钮", "engine": "apple_vision", "image_count": len(p_list), "cached": False}

        def _chat_runner(**kw):
            seen_ask_images.append(list(kw.get("image_paths") or []))
            return json.dumps({"intent": "chat", "answer": "看到了5张图"}, ensure_ascii=False)

        status_stub = {
            "configured_mode": "auto", "preferred_runtime": "local-deterministic",
            "has_enabled_agent": True, "default_model": "fixture",
        }
        with patch.object(agent_core, "agent_status", return_value=status_stub), \
             patch.object(line_routing, "extract_image_ocr_text", side_effect=_fake_ocr):
            res = agent_core.chat_turn(
                self.store, tid, "看看这五张图", page_context="bot",
                cli_agent="codex", attachment_ids=ids5, cli_qa_runner_fn=_chat_runner, include_state=False,
            )
            self.assertEqual(res["assistant_message"]["content"], "看到了5张图")
            self.assertEqual(seen_ocr_batches[0], paths5)
            self.assertEqual(seen_ask_images[0], paths5)

        # Helper to reset master thread cleanly so TurnScope stays bound to master
        def _reset_master_thread() -> str:
            with self.store.tx() as db:
                t_id = bot_hub.ensure_bot_thread(db, store_root=self.store.root)["id"]
                db.execute("DELETE FROM meta WHERE key LIKE 'agent_msg_attachments:%' OR key LIKE 'inspect:%'")
                db.execute("DELETE FROM agent_messages WHERE thread=?", (t_id,))
                db.execute("DELETE FROM secretary_turn_targets")
                db.execute("DELETE FROM secretary_bindings")
            return t_id

        # E06a + E06b-1: real two-turn select -> inspect_project resume passes images on step 1 only
        tid2 = _reset_master_thread()
        resume_ids, resume_paths = self._upload_pngs(4, prefix="res")
        beta_ids, beta_paths = self._upload_pngs(1, prefix="resb")
        ambig_ocr = lambda p_list, **kw: {"text": "generic button", "engine": "apple_vision", "image_count": len(p_list), "cached": False}
        with patch.object(agent_core, "agent_status", return_value=status_stub), \
             patch.object(agent_core.providers, "resolve_active_provider", return_value=None), \
             patch.object(line_routing, "extract_image_ocr_text", side_effect=ambig_ocr):
            r_t1 = agent_core.chat_turn(
                self.store, tid2, "帮我看下这个界面的代码", page_context="bot",
                cli_agent="codex", attachment_ids=resume_ids + beta_ids,
                cli_qa_runner_fn=lambda **kw: json.dumps({"intent": "inspect", "relation": "new", "terms": ["alpha"]}, ensure_ascii=False),
                include_state=False,
            )
        self.assertEqual([c["kind"] for c in r_t1["assistant_message"]["cards"]], ["inspect_project"])
        # Re-scope 5th upload to line_beta -> must NOT be resumed when selecting line_alpha (E06b-1)
        with self.store.tx() as db:
            row_b = db.execute("SELECT value FROM meta WHERE key=?", (f"upload:{beta_ids[0]}",)).fetchone()
            meta_b = json.loads(row_b[0])
            meta_b["line"] = "line_beta"
            db.execute("UPDATE meta SET value=? WHERE key=?", (json.dumps(meta_b), f"upload:{beta_ids[0]}"))

        step_imgs: list[list[str]] = []
        turn_answers = [
            {"intent": "select", "project": "Alpha", "request": "查 Alpha"},
            {"intent": "inspect", "relation": "same", "project": "Alpha", "terms": ["alpha_second_lookup"]},
            {"intent": "chat", "answer": "核查完成"},
        ]
        def _resume_runner(**kw):
            step_imgs.append(list(kw.get("image_paths") or []))
            return json.dumps(turn_answers[len(step_imgs) - 1], ensure_ascii=False)

        with patch.object(agent_core, "agent_status", return_value=status_stub), \
             patch.object(agent_core.providers, "resolve_active_provider", return_value=None), \
             patch.object(line_routing, "extract_image_ocr_text", side_effect=ambig_ocr), \
             patch("workbench.harness.turn", wraps=__import__("workbench.harness", fromlist=["turn"]).turn) as m_turn:
            res2 = agent_core.chat_turn(
                self.store, tid2, "查 Alpha", page_context="bot",
                cli_agent="codex", cli_qa_runner_fn=_resume_runner, include_state=False,
            )
            self.assertEqual(res2["assistant_message"]["content"], "核查完成")
            self.assertEqual(len(step_imgs), 3)
            self.assertEqual(step_imgs[0], [])
            self.assertEqual(step_imgs[1], resume_paths)
            self.assertNotIn(beta_paths[0], step_imgs[1])
            self.assertEqual(step_imgs[2], [])
            self.assertTrue(m_turn.call_args.kwargs["audit"].get("has_image"))

        # E06b-2: current turn carries its own new image -> does not overwrite or resend on step 1
        tid2b = _reset_master_thread()
        cur_ids, cur_paths = self._upload_pngs(1, prefix="cur")
        with patch.object(agent_core, "agent_status", return_value=status_stub), \
             patch.object(agent_core.providers, "resolve_active_provider", return_value=None), \
             patch.object(line_routing, "extract_image_ocr_text", side_effect=ambig_ocr):
            r_b1 = agent_core.chat_turn(
                self.store, tid2b, "帮我看老图代码", page_context="bot",
                cli_agent="codex", attachment_ids=resume_ids,
                cli_qa_runner_fn=lambda **kw: json.dumps({"intent": "inspect", "relation": "new", "terms": ["alpha"]}, ensure_ascii=False),
                include_state=False,
            )
        self.assertEqual([c["kind"] for c in r_b1["assistant_message"]["cards"]], ["inspect_project"])
        b_choices = r_b1["assistant_message"]["cards"][0]["choices"]
        alpha_idx = [c["id"] for c in b_choices].index("line_alpha") + 1
        cur_step_imgs: list[list[str]] = []
        cur_answers = [
            {"intent": "select", "project": "Alpha", "request": f"第{alpha_idx}个", "choice": alpha_idx, "basis": "ordinal", "vision": {"line": "Alpha", "confidence": 0.95, "role": "subject"}},
            {"intent": "chat", "answer": "按新图核查"},
        ]
        def _cur_runner(**kw):
            cur_step_imgs.append(list(kw.get("image_paths") or []))
            return json.dumps(cur_answers[len(cur_step_imgs) - 1], ensure_ascii=False)
        with patch.object(agent_core, "agent_status", return_value=status_stub), \
             patch.object(agent_core.providers, "resolve_active_provider", return_value=None), \
             patch.object(line_routing, "extract_image_ocr_text", side_effect=_fake_ocr):
            res2b = agent_core.chat_turn(
                self.store, tid2b, f"第{alpha_idx}个", page_context="bot",
                cli_agent="codex", attachment_ids=cur_ids, cli_qa_runner_fn=_cur_runner, include_state=False,
            )
            self.assertEqual(res2b["assistant_message"]["content"], "按新图核查")
            self.assertEqual(cur_step_imgs[0], cur_paths)
            self.assertEqual(cur_step_imgs[1], [])

        # E12: _image_batch_conflicts detects competing project name in 4th image
        tid3 = _reset_master_thread()
        seed_ids, _ = self._upload_pngs(1, prefix="cseed")
        with patch.object(agent_core, "agent_status", return_value=status_stub), \
             patch.object(agent_core.providers, "resolve_active_provider", return_value=None), \
             patch.object(line_routing, "extract_image_ocr_text", side_effect=ambig_ocr):
            r_c1 = agent_core.chat_turn(
                self.store, tid3, "帮我修一下按钮样式", page_context="bot",
                cli_agent="codex", attachment_ids=seed_ids,
                cli_qa_runner_fn=lambda **kw: json.dumps({
                    "intent": "execute", "request": "帮我修一下按钮样式",
                    "title": "修按钮", "summary": "修按钮样式", "flow": "build", "project": "",
                }, ensure_ascii=False),
                include_state=False,
            )
        self.assertEqual([c["kind"] for c in r_c1["assistant_message"]["cards"]], ["draft_project"])
        c_ids, c_paths = self._upload_pngs(4, prefix="conf")
        def _conflict_ocr(p_list, **kw):
            parts = ["Beta" if p == c_paths[3] else "generic header" for p in p_list]
            return {"text": "\n".join(parts), "engine": "apple_vision", "image_count": len(p_list), "cached": False}
        with patch.object(agent_core, "agent_status", return_value=status_stub), \
             patch.object(agent_core.providers, "resolve_active_provider", return_value=None), \
             patch.object(line_routing, "extract_image_ocr_text", side_effect=_conflict_ocr):
            res3 = agent_core.chat_turn(
                self.store, tid3, "放 Alpha", page_context="bot",
                cli_agent="codex", attachment_ids=c_ids,
                cli_qa_runner_fn=lambda **kw: json.dumps({"intent": "select", "project": "Alpha", "request": "放 Alpha"}, ensure_ascii=False),
                include_state=False,
            )
            self.assertIn("其他项目", res3["assistant_message"]["content"])

    # ── harness-v3 integration: original_png parity, API store_root, secretary_tools OCR ──
    def test_e16_original_png_preserved_without_downscale_and_fails_closed(self):
        raw_png = _make_png(width=4, height=4, rgb=(12, 34, 56), tag=b"orig-png")
        b64_png = base64.b64encode(raw_png).decode("ascii")
        img_file = self.root / "orig.png"
        img_file.write_bytes(raw_png)
        empty_file = self.root / "empty.png"
        empty_file.write_bytes(b"")
        deadline = self.clock + 20.0

        # API: sends raw PNG data URL without calling _encode_image_for_vision
        api_spec = {"kind": "api", "model": "gpt-4o", "supports_vision": True, "provider_cfg": {"id": "p1", "model": "gpt-4o"}}
        captured_payload = {}
        def _fake_api(cfg, payload):
            captured_payload.update(payload)
            return {"choices": [{"finish_reason": "stop", "message": {"content": "ok-api"}}]}
        with patch.object(line_routing, "_encode_image_for_vision", side_effect=AssertionError("must not downscale")), \
             patch.object(providers, "call_provider_chat", side_effect=_fake_api):
            out = secretary_pulse._light_transport(
                self.root, api_spec, deadline, "q", "sys", "", "full", [str(img_file)], original_png=True,
            )
            self.assertEqual(out, ("ok-api", "provider-direct", "gpt-4o"))
            self.assertEqual(
                captured_payload["messages"][-1]["content"][1]["image_url"]["url"],
                f"data:image/png;base64,{b64_png}",
            )
            self.assertIsNone(secretary_pulse._light_transport(
                self.root, api_spec, deadline, "q", "sys", "", "full", [str(empty_file)], original_png=True,
            ))

        # Antigravity: sends raw PNG bytes without calling _encode_image_raw_for_multimodal
        agy_spec = {"kind": "cli", "cli_id": "antigravity", "bin": "/bin/agy", "model": "m", "supports_vision": True}
        with patch.object(line_routing, "_encode_image_raw_for_multimodal", side_effect=AssertionError("must not downscale")), \
             patch.object(acp_client, "is_agy_acp_enabled", return_value=True), \
             patch.object(acp_client, "run_agy_acp_turn", return_value={"text": "ok-agy", "stop_reason": "end_turn"}) as m_agy:
            out = secretary_pulse._light_transport(
                self.root, agy_spec, deadline, "q", "sys", "", "full", [str(img_file)], original_png=True,
            )
            self.assertEqual(out, ("ok-agy", "cli-light:antigravity", "m"))
            self.assertEqual(m_agy.call_args.kwargs["image_blocks"], [{"type": "image", "mimeType": "image/png", "data": b64_png}])
            self.assertIsNone(secretary_pulse._light_transport(
                self.root, agy_spec, deadline, "q", "sys", "", "full", [str(empty_file)], original_png=True,
            ))

        # Codex: passes original path without calling _prepare_image_path_for_cli
        cdx_spec = {"kind": "cli", "cli_id": "codex", "bin": "/bin/codex", "model": "m", "supports_vision": True}
        with patch.object(line_routing, "_prepare_image_path_for_cli", side_effect=AssertionError("must not downscale")), \
             patch.object(codex_client, "prepare_persistent_codex_home", return_value=str(self.home)), \
             patch.object(codex_client, "is_enabled", return_value=True), \
             patch.object(codex_client, "supports_app_server", return_value=True), \
             patch.object(codex_client, "run_codex_app_server_turn", return_value={"text": "ok-cdx"}) as m_cdx:
            out = secretary_pulse._light_transport(
                self.root, cdx_spec, deadline, "q", "sys", "", "full", [str(img_file)], original_png=True,
            )
            self.assertEqual(out, ("ok-cdx", "cli-light:codex", "m"))
            self.assertEqual(m_cdx.call_args.kwargs["image_paths"], [str(img_file)])
            self.assertIsNone(secretary_pulse._light_transport(
                self.root, cdx_spec, deadline, "q", "sys", "", "full", [str(empty_file)], original_png=True,
            ))

        # Claude: sends raw PNG base64 in stream-json without calling _build_claude_stream_json_input
        cld_spec = {"kind": "cli", "cli_id": "claude", "bin": "/bin/claude", "model": "m", "supports_vision": True}
        ok_stdout = json.dumps({"type": "result", "subtype": "success", "result": "ok-cld"}) + "\n"
        with patch.object(line_routing, "_build_claude_stream_json_input", side_effect=AssertionError("must not downscale")), \
             patch.object(secretary_pulse.subprocess, "run", return_value=Mock(returncode=0, stdout=ok_stdout, stderr="")) as m_cld:
            out = secretary_pulse._light_transport(
                self.root, cld_spec, deadline, "q", "sys", "", "full", [str(img_file)], original_png=True,
            )
            self.assertEqual(out, ("ok-cld", "cli-light:claude", "m"))
            sent = json.loads(m_cld.call_args.kwargs["input"])
            self.assertEqual(sent["message"]["content"][1]["source"]["data"], b64_png)
            self.assertEqual(sent["message"]["content"][1]["source"]["media_type"], "image/png")
            self.assertIsNone(secretary_pulse._light_transport(
                self.root, cld_spec, deadline, "q", "sys", "", "full", [str(empty_file)], original_png=True,
            ))

    def test_e17_resolve_routing_engine_api_includes_store_root(self):
        prov = {"id": "p_vis", "model": "gpt-4o", "ready": True, "protocol": "openai"}
        direct = line_routing._resolve_routing_engine(None, self.root, provider_cfg=prov)
        self.assertEqual((direct or {}).get("store_root"), str(self.root))
        with self.store.read() as db:
            with patch.object(providers, "resolve_active_provider", return_value=prov), \
                 patch.object(providers, "provider_supports_vision", return_value=True):
                by_model = line_routing._resolve_routing_engine(db, self.root, agent="model:p_vis:gpt-4o")
                self.assertEqual((by_model or {}).get("store_root"), str(self.root))
                by_ds = line_routing._resolve_routing_engine(db, self.root, agent="deepseek")
                self.assertEqual((by_ds or {}).get("store_root"), str(self.root))

    def test_e18_secretary_tools_ocr_uncapped_five_images(self):
        from types import SimpleNamespace
        from workbench import brain_harness, secretary_tools
        _, paths = self._upload_pngs(5, prefix="st")
        atts = [{"kind": "image", "mime": "image/png", "path": p, "filename": Path(p).name} for p in paths]
        seen_ocr: list[list[str]] = []
        def _cap_ocr(plist, **kw):
            seen_ocr.append(list(plist))
            return {"text": "shot-4", "engine": "apple_vision", "image_count": len(plist), "cached": False}
        fake_res = SimpleNamespace(
            budget=SimpleNamespace(calls=1, started_at=self.clock, input_tokens=1, output_tokens=1, total_tokens=2, cached_tokens=0, parse_errors=0),
            transport="native", tool_events=[], dsh_telemetry=None, model="gpt-4o",
            timed_out=False, error=None, answer="ok",
        )
        with patch.object(line_routing, "extract_image_ocr_text", side_effect=_cap_ocr), \
             patch.object(brain_harness.NativeToolLoopBackend, "run", return_value=fake_res):
            res = secretary_tools.run_secretary_harness_turn(
                self.store,
                text="看这5张图",
                history=[],
                line="line_alpha",
                engine="model:p1:gpt-4o",
                params={},
                attachments=atts,
                executor="auto",
                focus=None,
                references=None,
                reference_ids=None,
                inherit_project_exec=False,
                inspection=None,
                user_authored=True,
                audit={},
                workspace_action=None,
                burst=None,
                provider_cfg={"id": "p1", "model": "gpt-4o"},
                cli_spec=None,
            )
            self.assertIsNotNone(res)
            self.assertEqual(seen_ocr, [paths])


if __name__ == "__main__":
    unittest.main()
