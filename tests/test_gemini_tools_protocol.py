"""Tests for Gemini native function calling & thoughtSignature preservation + Responses bridge."""
import json
import unittest

from workbench import providers, responses_bridge


class GeminiToolsProtocolTest(unittest.TestCase):
    def test_schema_sanitization_strips_unsupported_keywords_and_handles_nullable(self):
        raw = {
            "$schema": "http://json-schema.org/draft-07/schema#",
            "type": "object",
            "additionalProperties": False,
            "properties": {
                "project": {"type": ["string", "null"], "description": "项目名", "default": ""},
                "slots": {
                    "type": "array",
                    "items": {"type": "string", "enum": ["running", "today"]},
                },
            },
            "required": ["project"],
        }
        req = providers._gemini_request_from_openai({
            "model": "gemini-2.5-flash",
            "messages": [{"role": "user", "content": "查 running"}],
            "tools": [{"type": "function", "function": {"name": "query_wb", "description": "查询", "parameters": raw}}],
            "tool_choice": "auto",
        })
        decls = req["tools"][0]["functionDeclarations"]
        self.assertEqual(len(decls), 1)
        params = decls[0]["parameters"]
        self.assertNotIn("additionalProperties", params)
        self.assertNotIn("$schema", params)
        self.assertEqual(params["properties"]["project"]["type"], "string")
        self.assertTrue(params["properties"]["project"]["nullable"])
        self.assertNotIn("default", params["properties"]["project"])
        self.assertEqual(req["toolConfig"]["functionCallingConfig"]["mode"], "AUTO")

    def test_zero_arg_tool_omits_empty_parameters_for_gemini(self):
        req = providers._gemini_request_from_openai({
            "model": "gemini-2.5-flash",
            "messages": [{"role": "user", "content": "ok"}],
            "tools": [{"type": "function", "function": {"name": "ping", "description": "Ping", "parameters": {"type": "object", "properties": {}}}}],
        })
        self.assertNotIn("parameters", req["tools"][0]["functionDeclarations"][0])

    def test_roundtrip_preserves_thought_signature_and_groups_parallel_tool_results(self):
        gem_resp = {
            "candidates": [{
                "content": {
                    "role": "model",
                    "parts": [
                        {"thought": True, "text": "thinking..."},
                        {"functionCall": {"id": "c1", "name": "lookup_a", "args": {"k": 1}}, "thoughtSignature": "SIG_A"},
                        {"functionCall": {"id": "c2", "name": "lookup_b", "args": {"k": 2}}, "thoughtSignature": "SIG_B"},
                    ],
                }
            }],
            "usageMetadata": {"promptTokenCount": 10, "candidatesTokenCount": 5},
        }
        oa = providers._gemini_response_to_openai(gem_resp)
        msg = oa["choices"][0]["message"]
        self.assertEqual(oa["choices"][0]["finish_reason"], "tool_calls")
        self.assertEqual(len(msg["tool_calls"]), 2)
        self.assertEqual(msg["_gemini_raw_parts"][1]["thoughtSignature"], "SIG_A")

        next_req = providers._gemini_request_from_openai({
            "model": "gemini-2.5-flash",
            "messages": [
                {"role": "user", "content": "go"},
                msg,
                {"role": "tool", "tool_call_id": "c1", "content": json.dumps({"ok": 1})},
                {"role": "tool", "tool_call_id": "c2", "content": "plain text ok"},
            ],
        })
        self.assertEqual(len(next_req["contents"]), 3)
        self.assertEqual(next_req["contents"][1]["parts"][1]["thoughtSignature"], "SIG_A")
        self.assertEqual(next_req["contents"][2]["role"], "user")
        self.assertEqual(len(next_req["contents"][2]["parts"]), 2)
        self.assertEqual(next_req["contents"][2]["parts"][0]["functionResponse"]["name"], "lookup_a")
        self.assertEqual(next_req["contents"][2]["parts"][1]["functionResponse"]["response"], {"result": "plain text ok"})

    def test_responses_bridge_caches_thought_signature_across_turns(self):
        seen_reqs = []

        def fake_chat(prov, chat_req, timeout=90):
            seen_reqs.append(chat_req)
            if len(seen_reqs) == 1:
                return {
                    "model": "gemini-2.5-flash",
                    "choices": [{
                        "message": {
                            "role": "assistant",
                            "content": "",
                            "tool_calls": [{"id": "c_br_1", "type": "function", "function": {"name": "ping", "arguments": '{"x":1}'}}],
                            "_gemini_raw_parts": [{"functionCall": {"id": "c_br_1", "name": "ping", "args": {"x": 1}}, "thoughtSignature": "SIG_BR"}],
                        },
                        "finish_reason": "tool_calls",
                    }],
                    "usage": {"prompt_tokens": 3, "completion_tokens": 2, "total_tokens": 5},
                }
            return {
                "model": "gemini-2.5-flash",
                "choices": [{"message": {"role": "assistant", "content": "done"}, "finish_reason": "stop"}],
                "usage": {"prompt_tokens": 5, "completion_tokens": 2, "total_tokens": 7},
            }

        with responses_bridge.ProviderResponsesBridge({"id": "gemini", "model": "gemini-2.5-flash"}, chat_fn=fake_chat) as br:
            code1, _, body1 = br.handle_post(
                "/v1/responses",
                f"Bearer {br.bridge_token}",
                json.dumps({
                    "model": "gemini-2.5-flash",
                    "instructions": "sys",
                    "input": [{"type": "message", "role": "user", "content": [{"type": "input_text", "text": "hi"}]}],
                    "tools": [{"type": "function", "name": "ping", "description": "ping", "parameters": {"type": "object", "properties": {"x": {"type": "integer"}}}}],
                }).encode(),
            )
            self.assertEqual(code1, 200)
            r1 = json.loads(body1)
            self.assertEqual(r1["output"][0]["type"], "function_call")

            code2, _, body2 = br.handle_post(
                "/v1/responses",
                f"Bearer {br.bridge_token}",
                json.dumps({
                    "model": "gemini-2.5-flash",
                    "instructions": "sys",
                    "input": [
                        {"type": "message", "role": "user", "content": [{"type": "input_text", "text": "hi"}]},
                        {"type": "function_call", "call_id": "c_br_1", "name": "ping", "arguments": '{"x":1}'},
                        {"type": "function_call_output", "call_id": "c_br_1", "output": '{"pong":true}'},
                    ],
                }).encode(),
            )
            self.assertEqual(code2, 200)
            r2 = json.loads(body2)
            self.assertEqual(r2["output"][0]["content"][0]["text"], "done")
            asst_msg = seen_reqs[1]["messages"][2]
            self.assertEqual(asst_msg["_gemini_raw_parts"][0]["thoughtSignature"], "SIG_BR")

    def test_openai_responses_protocol_roundtrips_tools_and_function_calls(self):
        from workbench import brain_harness

        self.assertTrue(brain_harness.provider_supports_native_tools({
            "protocol": "openai_responses", "base_url": "https://api.openai.com/v1", "api_key": "k",
        }))
        self.assertFalse(brain_harness.provider_supports_native_tools({
            "protocol": "unknown_legacy", "base_url": "https://example.com", "api_key": "k",
        }))
        req = providers._openai_responses_request_from_openai({
            "model": "gpt-5",
            "messages": [
                {"role": "system", "content": "sys"},
                {"role": "user", "content": "hi"},
                {"role": "assistant", "content": "", "tool_calls": [{"id": "tc1", "type": "function", "function": {"name": "ping", "arguments": '{"a":1}'}}]},
                {"role": "tool", "tool_call_id": "tc1", "content": '{"ok":true}'},
            ],
            "tools": [{"type": "function", "function": {"name": "ping", "description": "p", "parameters": {"type": "object", "properties": {"a": {"type": "integer"}}}}}],
            "tool_choice": "auto",
        })
        self.assertEqual(req["tools"][0]["type"], "function")
        self.assertEqual(req["tools"][0]["name"], "ping")
        self.assertEqual(req["input"][1]["type"], "function_call")
        self.assertEqual(req["input"][2]["type"], "function_call_output")

        parsed = providers._openai_responses_to_openai({
            "output": [{"type": "function_call", "call_id": "fc_1", "name": "ping", "arguments": '{"a":2}'}],
            "usage": {"input_tokens": 10, "output_tokens": 5},
        })
        tc = parsed["choices"][0]["message"]["tool_calls"][0]
        self.assertEqual((tc["id"], tc["function"]["name"], tc["function"]["arguments"]), ("fc_1", "ping", '{"a":2}'))

    def test_gemini_thinking_output_headroom_and_anthropic_raw_blocks_plus_tool_choice(self):
        gem_req = providers._gemini_request_from_openai({
            "model": "gemini-2.5-flash",
            "max_tokens": 2048,
            "_effort": "medium",
            "messages": [{"role": "user", "content": "hi"}],
        })
        gen_cfg = gem_req["generationConfig"]
        self.assertEqual(gen_cfg["thinkingConfig"]["thinkingBudget"], 4096)
        self.assertGreaterEqual(gen_cfg["maxOutputTokens"], 4096 + 2048)

        anth_resp = providers._anthropic_response_to_openai({
            "content": [
                {"type": "thinking", "thinking": "step1", "signature": "sig-thk-1"},
                {"type": "tool_use", "id": "tu_1", "name": "submit_goal_plan", "input": {"operation": "discuss", "reply": "ok"}},
            ]
        })
        asst_msg = anth_resp["choices"][0]["message"]
        self.assertTrue(asst_msg.get("_anthropic_raw_blocks"))
        anth_req = providers._anthropic_request_from_openai({
            "model": "claude-sonnet-4-5",
            "_effort": "low",
            "messages": [
                {"role": "user", "content": "plan"},
                asst_msg,
                {"role": "tool", "tool_call_id": "tu_1", "content": '{"ok":true}'},
            ],
            "tools": [{"type": "function", "function": {"name": "submit_goal_plan", "description": "d", "parameters": {"type": "object", "properties": {}}}}],
            "tool_choice": "auto",
        })
        self.assertEqual(anth_req["tool_choice"], {"type": "auto"})
        self.assertEqual(anth_req["messages"][1]["content"][0]["signature"], "sig-thk-1")


if __name__ == "__main__":
    unittest.main()
