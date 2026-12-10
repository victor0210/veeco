"""Token usage, cache hit rate, and per-line/model cost tracking for Veeco."""
from __future__ import annotations

import copy
import json
import re
import threading
import time
from typing import Any

from .store import now, rows, uid

PRICING_META_KEY = "usage:pricing:v1"
_USAGE_CACHE_LOCK = threading.Lock()
_USAGE_SUMMARY_CACHE: dict[tuple[str, int, str], tuple[float, int, tuple[int, int, str], dict[str, Any]]] = {}
_USAGE_SUMMARY_TTL = 10.0
_USAGE_CACHE_GEN = 0


def clear_usage_cache() -> None:
    """Invalidate cached usage_summary entries after usage or pricing writes."""
    global _USAGE_CACHE_GEN
    with _USAGE_CACHE_LOCK:
        _USAGE_CACHE_GEN += 1
        _USAGE_SUMMARY_CACHE.clear()

# Default USD per 1M tokens: (input, output, cache_read, cache_write)
DEFAULT_PRICING: dict[str, dict[str, float]] = {
    "gpt-6": {"input": 2.50, "output": 10.00, "cache_read": 0.625, "cache_write": 2.50},
    "gpt-5": {"input": 2.50, "output": 10.00, "cache_read": 0.625, "cache_write": 2.50},
    "gpt-4o": {"input": 2.50, "output": 10.00, "cache_read": 1.25, "cache_write": 2.50},
    "gpt-4.1": {"input": 2.00, "output": 8.00, "cache_read": 0.50, "cache_write": 2.00},
    "o4-mini": {"input": 1.10, "output": 4.40, "cache_read": 0.275, "cache_write": 1.10},
    "o3": {"input": 2.00, "output": 8.00, "cache_read": 0.50, "cache_write": 2.00},
    "claude-sonnet-4": {"input": 3.00, "output": 15.00, "cache_read": 0.30, "cache_write": 3.75},
    "claude-opus-4": {"input": 15.00, "output": 75.00, "cache_read": 1.50, "cache_write": 18.75},
    "claude-haiku": {"input": 0.80, "output": 4.00, "cache_read": 0.08, "cache_write": 1.00},
    "claude-3.5": {"input": 3.00, "output": 15.00, "cache_read": 0.30, "cache_write": 3.75},
    "gemini-4": {"input": 1.25, "output": 10.00, "cache_read": 0.31, "cache_write": 1.25},
    "gemini-2.5-pro": {"input": 1.25, "output": 10.00, "cache_read": 0.31, "cache_write": 1.25},
    "gemini-2.5-flash": {"input": 0.15, "output": 0.60, "cache_read": 0.0375, "cache_write": 0.15},
    "gemini-2.0": {"input": 0.10, "output": 0.40, "cache_read": 0.025, "cache_write": 0.10},
    "gemini-3": {"input": 1.25, "output": 10.00, "cache_read": 0.31, "cache_write": 1.25},
    "deepseek-chat": {"input": 0.27, "output": 1.10, "cache_read": 0.07, "cache_write": 0.27},
    "deepseek-reasoner": {"input": 0.55, "output": 2.19, "cache_read": 0.14, "cache_write": 0.55},
    "grok": {"input": 3.00, "output": 15.00, "cache_read": 0.75, "cache_write": 3.00},
    "qwen": {"input": 0.40, "output": 1.20, "cache_read": 0.10, "cache_write": 0.40},
    "ollama": {"input": 0.0, "output": 0.0, "cache_read": 0.0, "cache_write": 0.0},
    "local": {"input": 0.0, "output": 0.0, "cache_read": 0.0, "cache_write": 0.0},
}


def get_pricing(db) -> dict[str, dict[str, float]]:
    merged = {k: dict(v) for k, v in DEFAULT_PRICING.items()}
    row = db.execute("SELECT value FROM meta WHERE key=?", (PRICING_META_KEY,)).fetchone()
    if row and row["value"]:
        try:
            custom = json.loads(row["value"])
            if isinstance(custom, dict):
                for model_key, vals in custom.items():
                    if not isinstance(vals, dict):
                        continue
                    clean_k = str(model_key or "").strip().lower()[:80]
                    if not clean_k:
                        continue
                    merged[clean_k] = {
                        "input": max(0.0, float(vals.get("input", 0.0))),
                        "output": max(0.0, float(vals.get("output", 0.0))),
                        "cache_read": max(0.0, float(vals.get("cache_read", 0.0))),
                        "cache_write": max(0.0, float(vals.get("cache_write", 0.0))),
                    }
        except (ValueError, TypeError):
            pass
    return merged


def save_pricing(db, overrides: dict[str, Any]) -> dict[str, dict[str, float]]:
    if not isinstance(overrides, dict):
        raise ValueError("pricing overrides must be a mapping")
    row = db.execute("SELECT value FROM meta WHERE key=?", (PRICING_META_KEY,)).fetchone()
    current: dict[str, dict[str, float]] = {}
    if row and row["value"]:
        try:
            loaded = json.loads(row["value"])
            if isinstance(loaded, dict):
                current = loaded
        except (ValueError, TypeError):
            current = {}
    for raw_k, vals in overrides.items():
        k = str(raw_k or "").strip().lower()[:80]
        if not k:
            continue
        if vals is None:
            current.pop(k, None)
            continue
        if not isinstance(vals, dict):
            continue
        current[k] = {
            "input": max(0.0, float(vals.get("input", 0.0))),
            "output": max(0.0, float(vals.get("output", 0.0))),
            "cache_read": max(0.0, float(vals.get("cache_read", vals.get("input", 0.0)))),
            "cache_write": max(0.0, float(vals.get("cache_write", vals.get("input", 0.0)))),
        }
    db.execute(
        "INSERT OR REPLACE INTO meta(key, value) VALUES(?, ?)",
        (PRICING_META_KEY, json.dumps(current, ensure_ascii=False)),
    )
    clear_usage_cache()
    return get_pricing(db)


def match_model_rate(model: str, pricing: dict[str, dict[str, float]], *, engine: str = "") -> dict[str, float]:
    eng_l = str(engine or "").strip().lower()
    m = str(model or "").strip().lower()
    if any(tok in eng_l for tok in ("local", "ollama", "lmstudio")) or "ollama" in m:
        return {"input": 0.0, "output": 0.0, "cache_read": 0.0, "cache_write": 0.0}
    if m in pricing:
        return pricing[m]
    # Longest prefix/substring match first
    for key in sorted(pricing.keys(), key=len, reverse=True):
        if key in m:
            return pricing[key]
    return {"input": 1.50, "output": 6.00, "cache_read": 0.375, "cache_write": 1.50}


def estimate_cost(
    model: str,
    input_tokens: int,
    output_tokens: int,
    cache_read_tokens: int = 0,
    cache_write_tokens: int = 0,
    pricing: dict[str, dict[str, float]] | None = None,
    *,
    engine: str = "",
) -> tuple[float, float]:
    """Return (estimated_cost_usd, cache_saved_usd)."""
    rates = match_model_rate(model, pricing or DEFAULT_PRICING, engine=engine)
    inp = max(0, int(input_tokens or 0))
    out = max(0, int(output_tokens or 0))
    cr = max(0, int(cache_read_tokens or 0))
    cw = max(0, int(cache_write_tokens or 0))
    cost = (
        inp * rates["input"]
        + out * rates["output"]
        + cr * rates["cache_read"]
        + cw * rates["cache_write"]
    ) / 1_000_000.0
    saved = max(0.0, cr * max(0.0, rates["input"] - rates["cache_read"]) / 1_000_000.0)
    return round(cost, 6), round(saved, 6)


def extract_usage_from_response(resp: dict | None) -> dict | None:
    """Normalize OpenAI / Anthropic / DeepSeek / Gemini response usage fields."""
    if not isinstance(resp, dict):
        return None
    u = resp.get("usage")
    if not isinstance(u, dict):
        u = resp.get("usageMetadata")
    if not isinstance(u, dict):
        return None
    # Native Gemini usageMetadata format
    if "promptTokenCount" in u or "candidatesTokenCount" in u:
        raw_in = max(0, int(u.get("promptTokenCount") or 0))
        out_val = max(0, int(u.get("candidatesTokenCount") or 0)) + max(0, int(u.get("thoughtsTokenCount") or 0))
        cache_read = max(0, int(u.get("cachedContentTokenCount") or 0))
        cache_reported = "cachedContentTokenCount" in u
        if raw_in == 0 and out_val == 0 and cache_read == 0:
            return None
        non_cached_in = max(0, raw_in - cache_read) if cache_read <= raw_in else raw_in
        ctx_tok = non_cached_in + cache_read + out_val
        return {
            "input_tokens": non_cached_in,
            "output_tokens": out_val,
            "cache_read_tokens": cache_read,
            "cache_write_tokens": 0,
            "cache_reported": bool(cache_reported),
            "context_tokens": ctx_tok,
        }
    used_prompt_tokens = "prompt_tokens" in u and u.get("prompt_tokens") is not None
    in_tok = u.get("prompt_tokens")
    if in_tok is None:
        in_tok = u.get("input_tokens")
    out_tok = u.get("completion_tokens")
    if out_tok is None:
        out_tok = u.get("output_tokens")
    if in_tok is None and out_tok is None:
        return None

    cache_read = 0
    cache_write = 0
    cache_reported = False

    # OpenAI prompt_tokens_details.cached_tokens or DeepSeek prompt_cache_hit_tokens
    details = u.get("prompt_tokens_details") or u.get("input_tokens_details")
    has_details_cached = isinstance(details, dict) and "cached_tokens" in details
    if has_details_cached:
        cache_read = int(details.get("cached_tokens") or 0)
        cache_reported = True
    has_ds_hit = "prompt_cache_hit_tokens" in u
    if has_ds_hit:
        cache_read = int(u.get("prompt_cache_hit_tokens") or 0)
        cache_reported = True
    has_ds_miss = "prompt_cache_miss_tokens" in u and u.get("prompt_cache_miss_tokens") is not None
    if has_ds_miss:
        cache_reported = True
    # Anthropic cache_read_input_tokens / cache_creation_input_tokens
    if "cache_read_input_tokens" in u:
        cache_read = int(u.get("cache_read_input_tokens") or 0)
        cache_reported = True
    if "cache_creation_input_tokens" in u:
        cache_write = int(u.get("cache_creation_input_tokens") or 0)
        cache_reported = True

    in_val = max(0, int(in_tok or 0))
    cache_read = max(0, cache_read)
    cache_write = max(0, cache_write)
    # Normalize non-cached input tokens so cached tokens are never double-counted:
    # - DeepSeek reports prompt_tokens = prompt_cache_hit_tokens + prompt_cache_miss_tokens
    # - OpenAI reports prompt_tokens inclusive of prompt_tokens_details.cached_tokens
    if has_ds_miss:
        in_val = max(0, int(u.get("prompt_cache_miss_tokens") or 0))
    elif (has_details_cached or (used_prompt_tokens and has_ds_hit)) and cache_read <= in_val:
        in_val = max(0, in_val - cache_read)

    out_val = max(0, int(out_tok or 0))
    ctx_tok = in_val + cache_read + cache_write + out_val
    return {
        "input_tokens": in_val,
        "output_tokens": out_val,
        "cache_read_tokens": cache_read,
        "cache_write_tokens": cache_write,
        "cache_reported": bool(cache_reported),
        "context_tokens": ctx_tok,
    }


_USAGE_JSON_RE = re.compile(r"\{[^{}]*(?:input_tokens|prompt_tokens|usage)[^{}]*\}")
_CODEX_TOKENS_RE = re.compile(r"tokens used\s*[:=]?\s*([0-9][0-9,]*)", re.I)


def extract_usage_from_cli_output(text: str) -> dict | None:
    """Best-effort parse of token usage emitted by local CLI stdout/stderr."""
    raw = str(text or "")
    if not raw.strip():
        return None
    for line in reversed(raw.splitlines()):
        s = line.strip()
        if s.startswith("{") and ("usage" in s or "input_tokens" in s or "prompt_tokens" in s):
            try:
                obj = json.loads(s)
                if isinstance(obj, dict):
                    cand = obj.get("usage") if isinstance(obj.get("usage"), dict) else obj
                    norm = extract_usage_from_response({"usage": cand})
                    if norm:
                        return norm
            except (ValueError, TypeError):
                pass
    for m in reversed(_USAGE_JSON_RE.findall(raw)):
        try:
            obj = json.loads(m)
            norm = extract_usage_from_response({"usage": obj})
            if norm:
                return norm
        except (ValueError, TypeError):
            pass
    m_tok = _CODEX_TOKENS_RE.search(raw)
    if m_tok:
        try:
            total = int(m_tok.group(1).replace(",", ""))
            if total > 0:
                in_est = int(total * 0.72)
                return {
                    "input_tokens": in_est,
                    "output_tokens": max(0, total - in_est),
                    "cache_read_tokens": 0,
                    "cache_write_tokens": 0,
                    "cache_reported": False,
                }
        except ValueError:
            pass
    return None


def record_usage(
    db,
    *,
    task_id: str,
    line_id: str,
    stage: int,
    engine: str,
    model: str,
    usage_data: dict | None,
    created: int | None = None,
) -> dict | None:
    if not isinstance(usage_data, dict):
        return None
    in_tok = max(0, int(usage_data.get("input_tokens") or 0))
    out_tok = max(0, int(usage_data.get("output_tokens") or 0))
    cr_tok = max(0, int(usage_data.get("cache_read_tokens") or 0))
    cw_tok = max(0, int(usage_data.get("cache_write_tokens") or 0))
    ctx_tok = max(0, int(usage_data.get("context_tokens") or 0))
    ctx_win = max(0, int(usage_data.get("context_window") or 0))
    if in_tok + out_tok + cr_tok + cw_tok == 0 and ctx_tok == 0:
        return None
    cache_rep = 1 if (usage_data.get("cache_reported") or cr_tok > 0 or cw_tok > 0) else 0
    pricing = get_pricing(db)
    eff_model = str(model or engine or "unknown")[:120]
    cost, _ = estimate_cost(eff_model, in_tok, out_tok, cr_tok, cw_tok, pricing, engine=engine)
    rec_id = uid()
    stamp = int(created or now())
    cols = {r[1] for r in db.execute("PRAGMA table_info(usage_records)").fetchall()}
    if "context_tokens" in cols and "context_window" in cols:
        db.execute(
            """INSERT INTO usage_records(
                id, task, line, stage, engine, model,
                input_tokens, output_tokens, cache_read_tokens, cache_write_tokens,
                cache_reported, estimated_cost, currency, created,
                context_tokens, context_window
            ) VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)""",
            (
                rec_id,
                str(task_id or ""),
                str(line_id or "personal"),
                int(stage or 0),
                str(engine or ""),
                eff_model,
                in_tok,
                out_tok,
                cr_tok,
                cw_tok,
                cache_rep,
                cost,
                "USD",
                stamp,
                ctx_tok,
                ctx_win,
            ),
        )
    else:
        db.execute(
            """INSERT INTO usage_records(
                id, task, line, stage, engine, model,
                input_tokens, output_tokens, cache_read_tokens, cache_write_tokens,
                cache_reported, estimated_cost, currency, created
            ) VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?,?)""",
            (
                rec_id,
                str(task_id or ""),
                str(line_id or "personal"),
                int(stage or 0),
                str(engine or ""),
                eff_model,
                in_tok,
                out_tok,
                cr_tok,
                cw_tok,
                cache_rep,
                cost,
                "USD",
                stamp,
            ),
        )
    clear_usage_cache()
    return {
        "id": rec_id,
        "task": task_id,
        "line": line_id,
        "engine": engine,
        "model": eff_model,
        "input_tokens": in_tok,
        "output_tokens": out_tok,
        "cache_read_tokens": cr_tok,
        "cache_write_tokens": cw_tok,
        "cache_reported": bool(cache_rep),
        "context_tokens": ctx_tok,
        "context_window": ctx_win,
        "estimated_cost": cost,
        "created": stamp,
    }


def usage_summary(db, *, days: int = 30, line: str | None = None) -> dict:
    days_clamped = max(1, min(int(days or 30), 365))
    clean_line = str(line or "")
    db_path = ""
    sig: tuple[int, int, str] | None = None
    try:
        db_list = db.execute("PRAGMA database_list").fetchall()
        for entry in db_list:
            if entry[1] == "main":
                db_path = str(entry[2] or "")
                break
        if db_path:
            rc = db.execute("SELECT count(*), coalesce(max(rowid), 0) FROM usage_records").fetchone()
            pr = db.execute("SELECT value FROM meta WHERE key=?", (PRICING_META_KEY,)).fetchone()
            sig = (int(rc[0] or 0), int(rc[1] or 0), str((pr["value"] if pr else "") or ""))
            ck = (db_path, days_clamped, clean_line)
            now_m = time.monotonic()
            with _USAGE_CACHE_LOCK:
                hit = _USAGE_SUMMARY_CACHE.get(ck)
                if hit is not None and (now_m - hit[0]) < _USAGE_SUMMARY_TTL and hit[1] == _USAGE_CACHE_GEN and hit[2] == sig:
                    return copy.deepcopy(hit[3])
    except Exception:
        db_path = ""
        sig = None
    since = int(time.time()) - days_clamped * 86400
    params: list[Any] = [since]
    where = "WHERE u.created >= ?"
    if line:
        where += " AND u.line = ?"
        params.append(str(line))

    recs = rows(
        db,
        f"""SELECT u.*, COALESCE(l.name, u.line) AS line_name, COALESCE(c.title, '') AS task_title
            FROM usage_records u
            LEFT JOIN lines l ON l.id = u.line
            LEFT JOIN candidates c ON c.id = u.task
            {where}
            ORDER BY u.created DESC""",
        tuple(params),
    )
    pricing = get_pricing(db)

    totals = {
        "records": len(recs),
        "input_tokens": 0,
        "output_tokens": 0,
        "cache_read_tokens": 0,
        "cache_write_tokens": 0,
        "total_tokens": 0,
        "estimated_cost": 0.0,
        "cache_saved_cost": 0.0,
        "cache_hit_rate": 0.0,
        "cache_reported_records": 0,
    }
    cache_denom = 0
    cache_num = 0
    by_line_map: dict[str, dict] = {}
    by_engine_map: dict[str, dict] = {}
    by_model_map: dict[str, dict] = {}
    by_day_map: dict[str, dict] = {}

    now_ts = int(time.time())
    # Pre-seed contiguous daily buckets for clean trend charts (cap to 90 days)
    trend_days = min(days_clamped, 90)
    for offset in range(trend_days - 1, -1, -1):
        day_lt = time.localtime(now_ts - offset * 86400)
        dk = time.strftime("%Y-%m-%d", day_lt)
        by_day_map[dk] = {
            "date": dk,
            "label": time.strftime("%m/%d", day_lt),
            "tokens": 0,
            "cost": 0.0,
            "records": 0,
        }

    recent_out: list[dict] = []
    for r in recs:
        in_t = int(r["input_tokens"] or 0)
        out_t = int(r["output_tokens"] or 0)
        cr_t = int(r["cache_read_tokens"] or 0)
        cw_t = int(r["cache_write_tokens"] or 0)
        cost_val, saved_val = estimate_cost(
            r["model"], in_t, out_t, cr_t, cw_t, pricing, engine=r["engine"]
        )
        tok_total = in_t + out_t + cr_t + cw_t
        totals["input_tokens"] += in_t
        totals["output_tokens"] += out_t
        totals["cache_read_tokens"] += cr_t
        totals["cache_write_tokens"] += cw_t
        totals["total_tokens"] += tok_total
        totals["estimated_cost"] += cost_val
        totals["cache_saved_cost"] += saved_val

        # Exclude upstreams that don't report cache telemetry from cache hit rate denominator
        # (legacy ACP rows that recorded non-zero cache tokens before cache_reported fix are still included)
        if int(r["cache_reported"] or 0) == 1 or cr_t > 0 or cw_t > 0:
            totals["cache_reported_records"] += 1
            cache_num += cr_t
            cache_denom += in_t + cr_t + cw_t

        rec_ts = int(r["created"] or 0)
        if rec_ts > 0:
            dk = time.strftime("%Y-%m-%d", time.localtime(rec_ts))
            if dk in by_day_map:
                by_day_map[dk]["tokens"] += tok_total
                by_day_map[dk]["cost"] += cost_val
                by_day_map[dk]["records"] += 1

        lk = str(r["line"] or "personal")
        if lk not in by_line_map:
            by_line_map[lk] = {
                "line": lk,
                "name": str(r["line_name"] or lk),
                "tokens": 0,
                "cost": 0.0,
                "records": 0,
            }
        by_line_map[lk]["tokens"] += tok_total
        by_line_map[lk]["cost"] += cost_val
        by_line_map[lk]["records"] += 1

        ek = str(r["engine"] or "unknown")
        if ek not in by_engine_map:
            by_engine_map[ek] = {"engine": ek, "tokens": 0, "cost": 0.0, "records": 0}
        by_engine_map[ek]["tokens"] += tok_total
        by_engine_map[ek]["cost"] += cost_val
        by_engine_map[ek]["records"] += 1

        mk = str(r["model"] or ek)
        if mk not in by_model_map:
            by_model_map[mk] = {
                "model": mk,
                "engine": ek,
                "tokens": 0,
                "input_tokens": 0,
                "output_tokens": 0,
                "cache_read_tokens": 0,
                "cost": 0.0,
                "records": 0,
            }
        by_model_map[mk]["tokens"] += tok_total
        by_model_map[mk]["input_tokens"] += in_t
        by_model_map[mk]["output_tokens"] += out_t
        by_model_map[mk]["cache_read_tokens"] += cr_t
        by_model_map[mk]["cost"] += cost_val
        by_model_map[mk]["records"] += 1

        if len(recent_out) < 30:
            recent_out.append({
                "id": r["id"],
                "task": r["task"],
                "task_title": r["task_title"],
                "line": r["line"],
                "line_name": r["line_name"],
                "engine": r["engine"],
                "model": r["model"],
                "input_tokens": in_t,
                "output_tokens": out_t,
                "cache_read_tokens": cr_t,
                "total_tokens": tok_total,
                "estimated_cost": round(cost_val, 4),
                "created": rec_ts,
            })

    totals["estimated_cost"] = round(totals["estimated_cost"], 4)
    totals["cache_saved_cost"] = round(totals["cache_saved_cost"], 4)
    totals["cache_hit_rate"] = round((cache_num / cache_denom) * 100.0, 1) if cache_denom > 0 else 0.0

    for bucket in (by_line_map, by_engine_map, by_model_map, by_day_map):
        for item in bucket.values():
            item["cost"] = round(item["cost"], 4)

    summary_out = {
        "days": days_clamped,
        "line": line or "",
        "totals": totals,
        "by_day": list(by_day_map.values()),
        "by_line": sorted(by_line_map.values(), key=lambda x: (x["cost"], x["tokens"]), reverse=True),
        "by_engine": sorted(by_engine_map.values(), key=lambda x: (x["cost"], x["tokens"]), reverse=True),
        "by_model": sorted(by_model_map.values(), key=lambda x: (x["cost"], x["tokens"]), reverse=True),
        "recent": recent_out,
        "pricing": pricing,
    }
    if db_path and sig is not None:
        ck = (db_path, days_clamped, clean_line)
        with _USAGE_CACHE_LOCK:
            _USAGE_SUMMARY_CACHE[ck] = (time.monotonic(), _USAGE_CACHE_GEN, sig, copy.deepcopy(summary_out))
    return summary_out
