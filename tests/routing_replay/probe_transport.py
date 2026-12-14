"""Single-host transport and bounded, redacted metering for opt-in synthetic probes."""
from collections import Counter
import hashlib
import http.client
import json
import re
import time

from workbench.store import Problem

MODEL = "deepseek-chat"
HOST = "api.deepseek.com"
PATH = "/chat/completions"
REVIEWS = frozenset(("独立复核", "反馈复核", "原意回看", "偏好复核", "重单复核"))
ROLES = REVIEWS | {"首判", "续答", "协议修复"}


def live_transport(key, *, timeout=18):
    """One HTTPS POST per attempt. No environment endpoints, redirects, retries or CLI."""
    secret = key.strip()
    if not secret or not 0 < timeout <= 18:
        raise ValueError("缺少密钥或超时参数无效")

    def send(payload):
        raw = json.dumps(payload, ensure_ascii=False).encode("utf-8")
        if secret.encode("utf-8") in raw:
            raise Problem("拒绝将凭据写入提示")
        conn = http.client.HTTPSConnection(HOST, 443, timeout=timeout)
        try:
            conn.request("POST", PATH, body=raw, headers={
                "Authorization": "Bearer " + secret, "Content-Type": "application/json",
                "Accept": "application/json", "Connection": "close",
            })
            resp = conn.getresponse()
            if resp.status != 200:
                # Never read or log an error body, which could contain a credential.
                raise Problem("DeepSeek 请求失败", resp.status)
            data = resp.read(1_000_001)
            if len(data) > 1_000_000:
                raise Problem("DeepSeek 回复过大", 502)
            result = json.loads(data)
            if secret in json.dumps(result, ensure_ascii=False):
                raise Problem("拒绝带凭据的回复", 502)
            return result
        finally:
            conn.close()

    return send


class ProbeBudget:
    """One allowance per explicit invocation. Count the request before the transport."""
    def __init__(self, call, limit, max_tokens):
        if not (type(limit) is int and 1 <= limit <= 24 and
                type(max_tokens) is int and 1 <= max_tokens <= 450):
            raise ValueError("无效的请求上限")
        self.call = call
        self.limit = limit
        self.max_tokens = max_tokens
        self.roles = Counter()
        self.tokens = []
        self.turn_calls = 0
        self.attempts = []

    def ask(self, role, prompt):
        if role not in ROLES or not isinstance(prompt, str) or not prompt.strip():
            raise RuntimeError("无效的探针阶段或提示")
        if any(part in prompt for part in ("/Users/", "/.runtime/", "DEEPSEEK_API_KEY")):
            raise RuntimeError("拒绝发送本机路径或凭据")
        if len(self.attempts) >= self.limit:
            raise RuntimeError(f"已达 {self.limit} 次请求上限，未完成的场景不计通过")
        if role == "首判":
            self.turn_calls = 0
        elif not self.turn_calls:
            raise RuntimeError("缺少本轮首判")
        if self.turn_calls >= 4:
            raise RuntimeError("已达单轮 4 次请求上限，未完成的场景不计通过")
        self.turn_calls += 1
        self.roles[role] += 1
        self.tokens.append(None)
        item = {"number": len(self.tokens), "turn": self.roles["首判"], "role": role, "status": "interrupted",
                "sha256": hashlib.sha256(prompt.encode("utf-8")).hexdigest()}
        self.attempts.append(item)
        start = time.monotonic()
        try:
            result = self.call({"model": MODEL, "temperature": 0, "max_tokens": self.max_tokens,
                                "messages": [{"role": "user", "content": prompt}]})
            model = result.get("model")
            if isinstance(model, str) and re.fullmatch(r"deepseek-[a-zA-Z0-9_.-]{1,64}", model):
                item["returned_model"] = model
            usage = result.get("usage")
            count = usage.get("total_tokens") if isinstance(usage, dict) else None
            if type(count) is int and count >= 0:
                self.tokens[-1] = count
            raw = result["choices"][0]["message"]["content"]
            if not isinstance(raw, str) or not raw.strip():
                raise ValueError("empty model reply")
            item["status"] = "ok"
            return raw
        except Exception as exc:
            code = exc.status if isinstance(exc, Problem) else None
            item["status"] = f"HTTP {code}" if type(code) is int else type(exc).__name__
            raise RuntimeError(f"DeepSeek 接口异常，第 {item['number']} 次 {role}，{item['status']}，停止抽查") from None
        finally:
            item["elapsed_ms"] = round((time.monotonic() - start) * 1000)
            item["tokens"] = self.tokens[-1]

    def report(self):
        total = sum(self.tokens) if all(n is not None for n in self.tokens) else "未知"
        print(MODEL, "请求数", len(self.tokens), "上限", self.limit, "分角色", dict(self.roles), "总 token", total)
        if self.attempts:
            print("逐次记录", json.dumps(self.attempts, ensure_ascii=False), flush=True)
