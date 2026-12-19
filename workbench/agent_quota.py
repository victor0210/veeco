"""Real-time subscription quota and API balance collector for Coding Agents.

Collects real quota/balance snapshots from official local CLI commands, local
session telemetry, passive stream events, and official provider balance APIs.
Never fabricates percentages and never exposes secrets or credentials.
"""
from __future__ import annotations

import json
import os
import re
import select
import shutil
import sqlite3
import subprocess
import sys
import threading
import time
import urllib.error
import urllib.request
from concurrent.futures import ThreadPoolExecutor, as_completed
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

from . import custom_agents, providers

QUOTA_CACHE_META_KEY = "usage:agent_quotas:v1"
CLAUDE_PASSIVE_META_KEY = "usage:agent_quota:passive:claude"
CACHE_TTL_SECONDS = 300
LOW_PCT_THRESHOLD = 20
WARN_PCT_THRESHOLD = 15

_CACHE_LOCK = threading.Lock()
_MEM_CACHE: dict[str, dict[str, Any]] = {}
_REFRESHING: set[str] = set()
_TASK_REFRESH_LAST: dict[str, float] = {}


def _cache_key(store_root: Path | str | None) -> str:
    if store_root:
        try:
            return str(Path(store_root).resolve())
        except OSError:
            return str(store_root)
    return "_default"


def _probe_disabled() -> bool:
    return str(os.getenv("APLIOT_QUOTA_DISABLE_PROBE") or "").strip().lower() in ("1", "true", "yes")


def _parse_iso_epoch(raw: str | int | float | None) -> int:
    if raw is None or raw == "":
        return 0
    if isinstance(raw, (int, float)):
        val = int(raw)
        if val > 10_000_000_000:  # ms -> s
            val = val // 1000
        return val if val > 86400 else 0
    s = str(raw).strip()
    if not s:
        return 0
    if s.isdigit():
        return _parse_iso_epoch(int(s))
    try:
        if s.endswith("Z"):
            s = s[:-1] + "+00:00"
        dt = datetime.fromisoformat(s)
        if dt.tzinfo is None:
            dt = dt.replace(tzinfo=timezone.utc)
        ts = int(dt.timestamp())
        return ts if ts > 86400 else 0
    except ValueError:
        return 0


def _window_labels_from_minutes(minutes: int | float | None, fallback: str = "限额") -> tuple[str, str]:
    try:
        m = int(round(float(minutes or 0)))
    except (TypeError, ValueError):
        m = 0
    if m <= 0:
        return fallback, fallback[:3]
    if 240 <= m <= 360:
        return "5h 限额", "5h"
    if m < 1440:
        hrs = max(1, round(m / 60))
        return f"{hrs}h 限额", f"{hrs}h"
    if m == 1440:
        return "日限额", "日"
    if m >= 9000:
        return "周限额", "周"
    days = max(1, round(m / 1440))
    return f"{days}天限额", f"{days}天"


def _status_from_pct(min_pct: int | None, *, supported: bool = True) -> str:
    if not supported:
        return "unsupported"
    if min_pct is None:
        return "ok"
    if min_pct <= 0:
        return "exhausted"
    if min_pct <= LOW_PCT_THRESHOLD:
        return "low"
    return "ok"


def _format_plan(raw: str | None) -> str:
    s = str(raw or "").strip()
    if not s:
        return ""
    low = s.lower()
    mapping = {
        "pro": "Pro",
        "plus": "Plus",
        "team": "Team",
        "enterprise": "Enterprise",
        "max": "Max",
        "free": "Free",
        "premium": "Premium",
        "business": "Business",
        "ultra": "Ultra",
    }
    return mapping.get(low, s[:32])


def _format_credits_amount(raw_balance: Any, unlimited: bool = False) -> dict[str, Any] | None:
    if unlimited:
        return {
            "label": "Credits",
            "display": "无限",
            "amount": None,
            "unit": "credits",
            "unlimited": True,
        }
    if raw_balance is None or str(raw_balance).strip() == "":
        return None
    try:
        val = float(str(raw_balance).replace(",", "").strip())
    except ValueError:
        return None
    disp = f"{int(round(val)):,} credits" if abs(val) >= 10 else f"{val:,.2f} credits"
    return {
        "label": "Credits",
        "display": disp,
        "amount": round(val, 2),
        "unit": "credits",
        "unlimited": False,
    }


def _has_usable_credits(credits: Any) -> bool:
    if not isinstance(credits, dict):
        return False
    if credits.get("unlimited"):
        return True
    amt = credits.get("amount")
    if amt is None:
        return False
    try:
        return float(amt) > 0.0
    except (TypeError, ValueError):
        return False


def _credits_summary_text(credits: dict[str, Any] | None) -> str:
    if not isinstance(credits, dict):
        return ""
    disp = str(credits.get("display") or "").strip()
    if credits.get("unlimited"):
        if not disp:
            return "无限 credits"
        return disp if "credits" in disp.lower() else f"{disp} credits"
    return disp


def _codex_summary_and_status(min_pct: int | None, credits: dict[str, Any] | None) -> tuple[str, str]:
    has_credits = _has_usable_credits(credits)
    if min_pct is not None and min_pct > 0:
        return f"{min_pct}%", _status_from_pct(min_pct, supported=True)
    if has_credits:
        return _credits_summary_text(credits), "ok"
    if min_pct is not None:
        return f"{min_pct}%", _status_from_pct(min_pct, supported=True)
    if credits:
        return _credits_summary_text(credits), "exhausted"
    return "", "ok"


def _normalize_quota_entry(entry: dict[str, Any]) -> dict[str, Any]:
    if not isinstance(entry, dict) or not entry.get("supported"):
        return entry
    min_pct = entry.get("min_remaining_pct")
    credits = entry.get("credits")
    if min_pct is not None:
        try:
            pct_val = int(min_pct)
        except (TypeError, ValueError):
            return entry
        if pct_val <= 0 and _has_usable_credits(credits):
            summary = _credits_summary_text(credits)
            if summary and (entry.get("summary_text") != summary or entry.get("status") != "ok"):
                fixed = dict(entry)
                fixed["summary_text"] = summary
                fixed["status"] = "ok"
                return fixed
    return entry


def _currency_symbol(currency: str) -> str:
    c = str(currency or "").strip().upper()
    if c == "CNY" or c == "RMB":
        return "¥"
    if c == "USD":
        return "$"
    if c == "EUR":
        return "€"
    return f"{c} " if c else ""


def parse_antigravity_usage_json(raw_text: str, *, now_ts: int | None = None) -> dict[str, Any] | None:
    """Parse stdout from `agy usage --json` into unified quota entry."""
    text = str(raw_text or "").strip()
    if not text:
        return None
    try:
        obj = json.loads(text)
    except ValueError:
        # Handle leading non-JSON log lines if any
        idx = text.find("{")
        if idx < 0:
            return None
        try:
            obj = json.loads(text[idx:])
        except ValueError:
            return None
    if not isinstance(obj, dict):
        return None
    cmd = obj.get("command") if isinstance(obj.get("command"), dict) else {}
    data = cmd.get("data") if isinstance(cmd.get("data"), dict) else {}
    raw_groups = data.get("groups") if isinstance(data.get("groups"), list) else []
    if not raw_groups:
        return None

    groups: list[dict[str, Any]] = []
    pcts: list[int] = []
    for g in raw_groups:
        if not isinstance(g, dict):
            continue
        gname = str(g.get("name") or "Quota").strip()[:48]
        buckets = g.get("buckets") if isinstance(g.get("buckets"), list) else []
        wins: list[dict[str, Any]] = []
        for b in buckets:
            if not isinstance(b, dict):
                continue
            rem_frac = b.get("remaining_fraction")
            if rem_frac is None:
                continue
            try:
                rem_pct = max(0, min(100, int(round(float(rem_frac) * 100.0))))
            except (TypeError, ValueError):
                continue
            wkind = str(b.get("window") or "").strip().lower()
            if wkind == "weekly":
                lbl, short_lbl = "周限额", "周"
            elif wkind == "5h":
                lbl, short_lbl = "5h 限额", "5h"
            else:
                raw_name = str(b.get("name") or wkind or "限额").strip()
                lbl = raw_name.replace(" Remaining", "").replace(" Limit", " 限额")[:24]
                short_lbl = wkind[:6] or lbl[:4]
            reset_at = _parse_iso_epoch(b.get("reset_time"))
            wins.append({
                "id": str(b.get("id") or f"{gname}:{wkind}")[:48],
                "label": lbl,
                "short_label": short_lbl,
                "remaining_pct": rem_pct,
                "used_pct": 100 - rem_pct,
                "reset_at": reset_at,
            })
            pcts.append(rem_pct)
        if wins:
            groups.append({"name": gname, "windows": wins})

    if not groups:
        return None

    min_pct = min(pcts) if pcts else None
    stamp = int(now_ts or time.time())
    return {
        "agent_id": "antigravity",
        "label": "Antigravity",
        "kind": "cli",
        "supported": True,
        "status": _status_from_pct(min_pct, supported=True),
        "plan": "",
        "summary_text": f"{min_pct}%" if min_pct is not None else "",
        "min_remaining_pct": min_pct,
        "groups": groups,
        "credits": None,
        "manage_url": "",
        "source": "agy_cli",
        "note": "",
        "updated_at": stamp,
        "error": "",
    }


def _parse_codex_rate_limits_obj(
    rl_obj: dict[str, Any],
    *,
    by_limit_id: dict[str, Any] | None = None,
    plan_override: str = "",
    source: str = "codex_app_server",
    now_ts: int | None = None,
) -> dict[str, Any] | None:
    if not isinstance(rl_obj, dict):
        return None
    plan = _format_plan(plan_override or rl_obj.get("planType") or rl_obj.get("plan_type"))

    def _extract_windows(bucket: dict[str, Any], prefix: str) -> list[dict[str, Any]]:
        out: list[dict[str, Any]] = []
        for slot in ("primary", "secondary"):
            w = bucket.get(slot)
            if not isinstance(w, dict):
                continue
            used = w.get("usedPercent")
            if used is None:
                used = w.get("used_percent")
            if used is None:
                continue
            try:
                used_pct = max(0, min(100, int(round(float(used)))))
            except (TypeError, ValueError):
                continue
            rem_pct = max(0, min(100, 100 - used_pct))
            mins = w.get("windowDurationMins")
            if mins is None:
                mins = w.get("window_minutes")
            lbl, short_lbl = _window_labels_from_minutes(mins)
            resets = _parse_iso_epoch(w.get("resetsAt") if "resetsAt" in w else w.get("resets_at"))
            out.append({
                "id": f"{prefix}:{slot}",
                "label": lbl,
                "short_label": short_lbl,
                "remaining_pct": rem_pct,
                "used_pct": used_pct,
                "reset_at": resets,
            })
        return out

    groups: list[dict[str, Any]] = []
    pcts: list[int] = []
    main_id = str(rl_obj.get("limitId") or rl_obj.get("limit_id") or "codex").strip()
    main_name = str(rl_obj.get("limitName") or rl_obj.get("limit_name") or "").strip() or "Codex 额度"
    main_wins = _extract_windows(rl_obj, main_id)
    if main_wins:
        groups.append({"name": main_name, "windows": main_wins})
        pcts.extend(w["remaining_pct"] for w in main_wins)

    if isinstance(by_limit_id, dict):
        for lid, sub in by_limit_id.items():
            if not isinstance(sub, dict) or str(lid) == main_id:
                continue
            sub_wins = _extract_windows(sub, str(lid))
            if sub_wins:
                sname = str(sub.get("limitName") or sub.get("limit_name") or lid).strip()[:40]
                groups.append({"name": sname, "windows": sub_wins})
                pcts.extend(w["remaining_pct"] for w in sub_wins)

    cred_raw = rl_obj.get("credits") if isinstance(rl_obj.get("credits"), dict) else None
    credits = None
    if cred_raw and (cred_raw.get("hasCredits") or cred_raw.get("has_credits") or cred_raw.get("unlimited")):
        credits = _format_credits_amount(cred_raw.get("balance"), unlimited=bool(cred_raw.get("unlimited")))

    if not groups and not credits:
        return None

    min_pct = min(pcts) if pcts else None
    summary, status = _codex_summary_and_status(min_pct, credits)
    stamp = int(now_ts or time.time())
    return {
        "agent_id": "codex",
        "label": "Codex",
        "kind": "cli",
        "supported": True,
        "status": status,
        "plan": plan,
        "summary_text": summary,
        "min_remaining_pct": min_pct,
        "groups": groups,
        "credits": credits,
        "manage_url": "https://chatgpt.com/codex/settings/usage",
        "source": source,
        "note": "",
        "updated_at": stamp,
        "error": "",
    }


def _read_codex_session_rate_limits(codex_home: Path | None = None) -> dict[str, Any] | None:
    base = codex_home or Path(os.getenv("CODEX_HOME") or (Path.home() / ".codex"))
    sess_dir = base / "sessions"
    if not sess_dir.is_dir():
        return None
    try:
        candidates = sorted(
            (p for p in sess_dir.rglob("*.jsonl") if p.is_file()),
            key=lambda p: p.stat().st_mtime,
            reverse=True,
        )[:8]
    except OSError:
        return None

    for jf in candidates:
        try:
            st = jf.stat()
            size = st.st_size
            if size <= 0:
                continue
            read_len = min(size, 256 * 1024)
            with jf.open("rb") as fp:
                if size > read_len:
                    fp.seek(size - read_len)
                chunk = fp.read(read_len).decode("utf-8", errors="ignore")
            for line in reversed(chunk.splitlines()):
                if "rate_limits" not in line:
                    continue
                try:
                    obj = json.loads(line)
                except ValueError:
                    continue
                payload = obj.get("payload") if isinstance(obj.get("payload"), dict) else obj
                rl = payload.get("rate_limits") if isinstance(payload, dict) else None
                if isinstance(rl, dict) and (rl.get("primary") or rl.get("credits")):
                    parsed = _parse_codex_rate_limits_obj(
                        rl,
                        source="codex_session_cache",
                        now_ts=int(st.st_mtime),
                    )
                    if parsed:
                        return parsed
        except OSError:
            continue
    return None


def probe_codex(executable: str = "codex", *, codex_home: Path | None = None, timeout: float = 10.0) -> dict[str, Any]:
    exe = shutil.which(executable) or (executable if os.path.isfile(executable) else "")
    if exe:
        proc = None
        try:
            proc = subprocess.Popen(
                [exe, "app-server"],
                stdin=subprocess.PIPE,
                stdout=subprocess.PIPE,
                stderr=subprocess.PIPE,
                text=True,
                bufsize=1,
            )

            def _send(msg: dict[str, Any]) -> None:
                if proc and proc.stdin:
                    proc.stdin.write(json.dumps(msg) + "\n")
                    proc.stdin.flush()

            _send({
                "jsonrpc": "2.0",
                "id": 1,
                "method": "initialize",
                "params": {"clientInfo": {"name": "veeco", "version": "1.0"}},
            })
            deadline = time.monotonic() + max(2.0, timeout)
            got_init = False
            rl_res: dict[str, Any] | None = None
            acc_plan = ""
            while time.monotonic() < deadline and proc.stdout is not None:
                rem = max(0.05, min(0.25, deadline - time.monotonic()))
                ready, _, _ = select.select([proc.stdout], [], [], rem)
                if not ready:
                    if proc.poll() is not None:
                        break
                    continue
                line = proc.stdout.readline()
                if not line:
                    break
                try:
                    obj = json.loads(line)
                except ValueError:
                    continue
                rid = obj.get("id")
                if rid == 1 and not got_init:
                    got_init = True
                    _send({"jsonrpc": "2.0", "method": "initialized", "params": {}})
                    _send({"jsonrpc": "2.0", "id": 2, "method": "account/rateLimits/read", "params": {}})
                    _send({"jsonrpc": "2.0", "id": 3, "method": "account/read", "params": {}})
                elif rid == 2 and isinstance(obj.get("result"), dict):
                    rl_res = obj["result"]
                    if acc_plan:
                        break
                elif rid == 3 and isinstance(obj.get("result"), dict):
                    acct = obj["result"].get("account")
                    if isinstance(acct, dict):
                        acc_plan = str(acct.get("planType") or "")
                    if rl_res is not None:
                        break
            if rl_res and isinstance(rl_res.get("rateLimits"), dict):
                parsed = _parse_codex_rate_limits_obj(
                    rl_res["rateLimits"],
                    by_limit_id=rl_res.get("rateLimitsByLimitId"),
                    plan_override=acc_plan,
                    source="codex_app_server",
                )
                if parsed:
                    return parsed
        except (OSError, subprocess.SubprocessError, ValueError):
            pass
        finally:
            if proc is not None:
                try:
                    proc.terminate()
                    proc.wait(timeout=1.5)
                except Exception:
                    try:
                        proc.kill()
                    except Exception:
                        pass

    cached = _read_codex_session_rate_limits(codex_home=codex_home)
    if cached:
        return cached
    return {
        "agent_id": "codex",
        "label": "Codex",
        "kind": "cli",
        "supported": False,
        "status": "unsupported",
        "plan": "",
        "summary_text": "",
        "min_remaining_pct": None,
        "groups": [],
        "credits": None,
        "manage_url": "https://chatgpt.com/codex/settings/usage",
        "source": "codex_probe",
        "note": "暂未获取到 Codex 额度，请确认已登录 Codex CLI",
        "updated_at": int(time.time()),
        "error": "",
    }


def probe_antigravity(executable: str = "agy", *, timeout: float = 20.0) -> dict[str, Any]:
    exe = shutil.which(executable) or (executable if os.path.isfile(executable) else "")
    err = ""
    if exe:
        try:
            res = subprocess.run(
                [exe, "usage", "--json"],
                capture_output=True,
                text=True,
                timeout=timeout,
            )
            if res.returncode == 0 and res.stdout:
                parsed = parse_antigravity_usage_json(res.stdout)
                if parsed:
                    return parsed
            err = (res.stderr or res.stdout or "").strip()[:160]
        except (OSError, subprocess.SubprocessError) as exc:
            err = str(exc)[:160]
    return {
        "agent_id": "antigravity",
        "label": "Antigravity",
        "kind": "cli",
        "supported": False,
        "status": "error" if err else "unsupported",
        "plan": "",
        "summary_text": "",
        "min_remaining_pct": None,
        "groups": [],
        "credits": None,
        "manage_url": "",
        "source": "agy_cli",
        "note": "暂未获取到 Antigravity 额度" if not err else "Antigravity 额度查询暂时不可用",
        "updated_at": int(time.time()),
        "error": err,
    }


def _load_claude_passive(db) -> dict[str, Any] | None:
    if db is None:
        return None
    try:
        row = db.execute("SELECT value FROM meta WHERE key=?", (CLAUDE_PASSIVE_META_KEY,)).fetchone()
        if row and row["value"]:
            obj = json.loads(row["value"])
            if isinstance(obj, dict):
                return obj
    except Exception:
        pass
    return None


def record_passive_claude_rate_limit(
    rate_limit_info: dict[str, Any] | None,
    *,
    db=None,
    store_root: Path | str | None = None,
) -> dict[str, Any] | None:
    """Persist passive rate_limit_event observed from Claude Code stream-json."""
    if not isinstance(rate_limit_info, dict):
        return None
    now_ts = int(time.time())
    rl_type = str(rate_limit_info.get("rateLimitType") or rate_limit_info.get("rate_limit_type") or "").strip().lower()
    if rl_type in ("five_hour", "5h", "session"):
        wid, lbl, short_lbl = "claude-5h", "5h 限额", "5h"
    elif rl_type in ("seven_day", "weekly", "7d"):
        wid, lbl, short_lbl = "claude-weekly", "周限额", "周"
    else:
        wid = f"claude-{rl_type or 'limit'}"[:32]
        lbl = rl_type or "限额"
        short_lbl = lbl[:4]

    util = rate_limit_info.get("utilization")
    rem_pct: int | None = None
    if util is not None:
        try:
            uval = float(util)
            used = int(round(uval * 100.0)) if uval <= 1.0 else int(round(uval))
            rem_pct = max(0, min(100, 100 - used))
        except (TypeError, ValueError):
            rem_pct = None
    elif str(rate_limit_info.get("status") or "").lower() == "rejected":
        rem_pct = 0

    if rem_pct is None:
        return None

    reset_at = _parse_iso_epoch(rate_limit_info.get("resetsAt") or rate_limit_info.get("resets_at"))
    win = {
        "id": wid,
        "label": lbl,
        "short_label": short_lbl,
        "remaining_pct": rem_pct,
        "used_pct": 100 - rem_pct,
        "reset_at": reset_at,
        "updated_at": now_ts,
    }

    existing: dict[str, Any] = {}
    conn = db
    own_conn = False
    try:
        if conn is None and store_root:
            db_file = Path(store_root) / "workbench.sqlite3"
            if db_file.is_file():
                conn = sqlite3.connect(str(db_file), timeout=3.0)
                conn.row_factory = sqlite3.Row
                own_conn = True
        if conn is not None:
            prev = _load_claude_passive(conn)
            if isinstance(prev, dict):
                existing = dict(prev)
            wins_map = existing.get("windows") if isinstance(existing.get("windows"), dict) else {}
            wins_map[wid] = win
            existing["windows"] = wins_map
            existing["updated_at"] = now_ts
            conn.execute(
                "INSERT OR REPLACE INTO meta(key, value) VALUES(?, ?)",
                (CLAUDE_PASSIVE_META_KEY, json.dumps(existing, ensure_ascii=False)),
            )
            if own_conn:
                conn.commit()
    except Exception:
        pass
    finally:
        if own_conn and conn is not None:
            try:
                conn.close()
            except Exception:
                pass
    return win


def probe_claude(executable: str = "claude", *, passive_data: dict[str, Any] | None = None, timeout: float = 6.0) -> dict[str, Any] | None:
    plan = ""
    logged_in = False
    is_official = True
    # Check if user redirected Claude CLI to a third-party non-official base URL
    base_url = str(os.getenv("ANTHROPIC_BASE_URL") or "").strip().lower()
    if base_url and "anthropic.com" not in base_url:
        is_official = False

    exe = shutil.which(executable) or (executable if os.path.isfile(executable) else "")
    if exe:
        try:
            res = subprocess.run([exe, "auth", "status"], capture_output=True, text=True, timeout=timeout)
            if res.returncode == 0 and res.stdout.strip().startswith("{"):
                st = json.loads(res.stdout)
                if isinstance(st, dict):
                    logged_in = bool(st.get("loggedIn", False))
                    api_prov = str(st.get("apiProvider") or "").strip().lower()
                    if api_prov and api_prov not in ("firstparty", "first_party", "anthropic"):
                        is_official = False
                    method = str(st.get("authMethod") or "").lower()
                    if "oauth" in method:
                        plan = "Claude 订阅"
                    elif "api" in method:
                        plan = "Anthropic 官方"
        except (OSError, subprocess.SubprocessError, ValueError):
            pass

    if not is_official:
        return None

    now_ts = int(time.time())
    wins: list[dict[str, Any]] = []
    if isinstance(passive_data, dict):
        wmap = passive_data.get("windows") if isinstance(passive_data.get("windows"), dict) else {}
        for w in wmap.values():
            if not isinstance(w, dict):
                continue
            upd = int(w.get("updated_at") or 0)
            rst = int(w.get("reset_at") or 0)
            if (rst > now_ts) or (now_ts - upd <= 12 * 3600):
                wins.append({
                    "id": str(w.get("id") or "claude"),
                    "label": str(w.get("label") or "限额"),
                    "short_label": str(w.get("short_label") or "限额"),
                    "remaining_pct": max(0, min(100, int(w.get("remaining_pct", 0)))),
                    "used_pct": max(0, min(100, int(w.get("used_pct", 0)))),
                    "reset_at": rst,
                })

    if wins:
        min_pct = min(w["remaining_pct"] for w in wins)
        return {
            "agent_id": "claude",
            "label": "Claude Code",
            "kind": "cli",
            "supported": True,
            "status": _status_from_pct(min_pct, supported=True),
            "plan": plan or "Claude 订阅",
            "summary_text": f"{min_pct}%",
            "min_remaining_pct": min_pct,
            "groups": [{"name": "Claude 限额", "windows": wins}],
            "credits": None,
            "manage_url": "https://claude.ai/settings/usage",
            "source": "claude_passive",
            "note": "来自最近一次任务回传",
            "updated_at": int(passive_data.get("updated_at") or now_ts) if isinstance(passive_data, dict) else now_ts,
            "error": "",
        }

    if not logged_in:
        return None

    return {
        "agent_id": "claude",
        "label": "Claude Code",
        "kind": "cli",
        "supported": False,
        "status": "unsupported",
        "plan": plan or "Claude 订阅",
        "summary_text": "",
        "min_remaining_pct": None,
        "groups": [],
        "credits": None,
        "manage_url": "https://claude.ai/settings/usage",
        "source": "claude_auth_status",
        "note": "Claude CLI 未开放独立余额查询，执行任务时自动同步限流窗口",
        "updated_at": now_ts,
        "error": "",
    }


def probe_cursor(executable: str = "agent", *, timeout: float = 8.0) -> dict[str, Any]:
    plan = ""
    exe = shutil.which(executable) or shutil.which("cursor-agent") or (executable if os.path.isfile(executable) else "")
    if exe:
        try:
            res = subprocess.run([exe, "about"], capture_output=True, text=True, timeout=timeout)
            if res.returncode == 0 and res.stdout:
                m = re.search(r"Subscription\s+Tier\s+(.+)", res.stdout, re.I)
                if m:
                    plan = _format_plan(m.group(1).strip())
        except (OSError, subprocess.SubprocessError):
            pass
    return {
        "agent_id": "cli:cursor_agent",
        "label": "Cursor",
        "kind": "cli",
        "supported": False,
        "status": "unsupported",
        "plan": plan,
        "summary_text": "",
        "min_remaining_pct": None,
        "groups": [],
        "credits": None,
        "manage_url": "https://cursor.com/dashboard?tab=billing",
        "source": "cursor_cli",
        "note": "Cursor CLI 暂未开放剩余额度查询接口",
        "updated_at": int(time.time()),
        "error": "",
    }


def _read_dotenv_value(path: Path, key_name: str) -> str:
    if not path.is_file():
        return ""
    try:
        for line in path.read_text(encoding="utf-8", errors="ignore").splitlines():
            s = line.strip()
            if not s or s.startswith("#"):
                continue
            if s.startswith("export "):
                s = s[7:].strip()
            if s.startswith(f"{key_name}="):
                return s.split("=", 1)[1].strip().strip('"').strip("'")
    except OSError:
        pass
    return ""


def _read_hermes_provider_hint(hermes_home: Path | None = None) -> tuple[str, str]:
    """Return (provider, base_url) from ~/.hermes/config.yaml without PyYAML."""
    base = hermes_home or (Path.home() / ".hermes")
    cfg_path = base / "config.yaml"
    if not cfg_path.is_file():
        return "", ""
    in_model = False
    prov = ""
    base_url = ""
    try:
        for raw in cfg_path.read_text(encoding="utf-8", errors="ignore").splitlines():
            if not raw.strip() or raw.lstrip().startswith("#"):
                continue
            indent = len(raw) - len(raw.lstrip(" "))
            if indent == 0:
                in_model = raw.strip().startswith("model:")
                continue
            if in_model and indent >= 2:
                s = raw.strip()
                if s.startswith("provider:"):
                    prov = s.split(":", 1)[1].strip().strip('"').strip("'")
                elif s.startswith("base_url:"):
                    base_url = s.split(":", 1)[1].strip().strip('"').strip("'")
    except OSError:
        pass
    return prov, base_url


def fetch_deepseek_balance(api_key: str, *, timeout: float = 5.0) -> dict[str, Any] | None:
    """Call DeepSeek official GET /user/balance endpoint."""
    key = str(api_key or "").strip()
    if not key:
        return None
    req = urllib.request.Request(
        "https://api.deepseek.com/user/balance",
        headers={"Authorization": f"Bearer {key}", "Accept": "application/json"},
        method="GET",
    )
    try:
        with urllib.request.urlopen(req, timeout=timeout) as resp:
            payload = json.loads(resp.read().decode("utf-8", errors="ignore"))
    except (urllib.error.URLError, TimeoutError, ValueError, OSError):
        return None
    if not isinstance(payload, dict):
        return None
    infos = payload.get("balance_infos") if isinstance(payload.get("balance_infos"), list) else []
    if not infos:
        return None
    # Prefer CNY entry if multiple exist
    chosen = next((b for b in infos if isinstance(b, dict) and str(b.get("currency") or "").upper() == "CNY"), infos[0])
    if not isinstance(chosen, dict):
        return None
    currency = str(chosen.get("currency") or "USD").upper()
    try:
        total = float(chosen.get("total_balance") or 0.0)
    except (TypeError, ValueError):
        total = 0.0
    try:
        granted = float(chosen.get("granted_balance") or 0.0)
    except (TypeError, ValueError):
        granted = 0.0
    try:
        topped = float(chosen.get("topped_up_balance") or 0.0)
    except (TypeError, ValueError):
        topped = 0.0
    is_avail = bool(payload.get("is_available", total > 0))
    sym = _currency_symbol(currency)
    disp = f"{sym}{total:.2f}"
    low_thresh = 5.0 if currency == "CNY" else 1.0
    status = "exhausted" if (not is_avail or total <= 0.0) else ("low" if total < low_thresh else "ok")
    return {
        "currency": currency,
        "total": round(total, 2),
        "granted": round(granted, 2),
        "topped_up": round(topped, 2),
        "display": disp,
        "is_available": is_avail,
        "status": status,
    }


def _deepseek_balance_entry(
    agent_id: str,
    label: str,
    kind: str,
    bal: dict[str, Any],
    *,
    plan: str = "DeepSeek API",
    now_ts: int | None = None,
) -> dict[str, Any]:
    stamp = int(now_ts or time.time())
    sym = _currency_symbol(bal["currency"])
    detail_parts = []
    if bal.get("topped_up", 0) > 0:
        detail_parts.append(f"充值 {sym}{bal['topped_up']:.2f}")
    if bal.get("granted", 0) > 0:
        detail_parts.append(f"赠送 {sym}{bal['granted']:.2f}")
    return {
        "agent_id": agent_id,
        "label": label,
        "kind": kind,
        "supported": True,
        "status": bal["status"],
        "plan": plan,
        "summary_text": bal["display"],
        "min_remaining_pct": 0 if bal["status"] == "exhausted" else None,
        "groups": [],
        "credits": {
            "label": "API 余额",
            "display": bal["display"],
            "amount": bal["total"],
            "unit": bal["currency"],
            "unlimited": False,
            "detail": " · ".join(detail_parts),
        },
        "manage_url": "https://platform.deepseek.com/usage",
        "source": "deepseek_api",
        "note": "",
        "updated_at": stamp,
        "error": "",
    }


def probe_hermes(
    *,
    store_root: Path | str | None = None,
    hermes_home: Path | None = None,
    deepseek_balance_cache: dict[str, Any] | None = None,
) -> tuple[dict[str, Any], dict[str, Any] | None]:
    """Hermes is a multi-provider harness with no standalone subscription quota."""
    base = hermes_home or (Path.home() / ".hermes")
    prov, base_url = _read_hermes_provider_hint(base)
    now_ts = int(time.time())
    low_url = base_url.lower()
    low_prov = prov.lower()

    if any(h in low_url for h in ("127.0.0.1", "localhost", "::1")) or low_prov in ("ollama", "omlx", "local"):
        return {
            "agent_id": "cli:hermes",
            "label": "Hermes",
            "kind": "cli",
            "supported": False,
            "status": "unsupported",
            "plan": "本地模型",
            "summary_text": "",
            "min_remaining_pct": None,
            "groups": [],
            "credits": None,
            "manage_url": "",
            "source": "hermes_config",
            "note": "Hermes 本身无独立订阅额度，当前使用本地推理",
            "updated_at": now_ts,
            "error": "",
        }, deepseek_balance_cache

    return {
        "agent_id": "cli:hermes",
        "label": "Hermes",
        "kind": "cli",
        "supported": False,
        "status": "unsupported",
        "plan": "多后端",
        "summary_text": "",
        "min_remaining_pct": None,
        "groups": [],
        "credits": None,
        "manage_url": "",
        "source": "hermes_config",
        "note": "Hermes 无自有订阅额度，消耗按所选底层模型或 API 提供商单独计费",
        "updated_at": now_ts,
        "error": "",
    }, deepseek_balance_cache


ALLOWED_QUOTA_AGENTS = ("codex", "claude", "antigravity", "cli:cursor_agent")


def _build_snapshot_payload(items_map: dict[str, dict[str, Any]], *, updated_at: int, refreshing: bool = False) -> dict[str, Any]:
    items = [_normalize_quota_entry(items_map[k]) for k in ALLOWED_QUOTA_AGENTS if k in items_map and isinstance(items_map[k], dict)]
    return {
        "items": items,
        "by_agent": {it["agent_id"]: it for it in items},
        "updated_at": int(updated_at or 0),
        "ttl_seconds": CACHE_TTL_SECONDS,
        "refreshing": bool(refreshing),
    }


def _load_persisted_snapshot(db) -> dict[str, Any] | None:
    if db is None:
        return None
    try:
        row = db.execute("SELECT value FROM meta WHERE key=?", (QUOTA_CACHE_META_KEY,)).fetchone()
        if row and row["value"]:
            obj = json.loads(row["value"])
            if isinstance(obj, dict) and isinstance(obj.get("by_agent"), dict):
                return _build_snapshot_payload(
                    obj["by_agent"],
                    updated_at=int(obj.get("updated_at") or 0),
                    refreshing=bool(obj.get("refreshing")),
                )
    except Exception:
        pass
    return None


def _save_persisted_snapshot(db, snap: dict[str, Any]) -> None:
    if db is None:
        return
    try:
        db.execute(
            "INSERT OR REPLACE INTO meta(key, value) VALUES(?, ?)",
            (QUOTA_CACHE_META_KEY, json.dumps(snap, ensure_ascii=False)),
        )
    except Exception:
        pass


def prepare_quota_probe_plan(
    db,
    store_root: Path | str | None,
    only_agent: str | None = None,
) -> dict[str, Any]:
    """Read CLI/provider config inside a short DB read so probes run unlocked."""
    cli_agents = providers.list_cli_agents(db) if db is not None else []
    custom_list = custom_agents.list_custom_agents(db) if db is not None else []
    passive_claude = _load_claude_passive(db)
    secrets_map = providers._read_secrets(store_root)
    return {
        "store_root": str(store_root) if store_root else "",
        "only_agent": str(only_agent or "").strip().lower(),
        "cli_by_id": {c["id"]: c for c in cli_agents if c.get("installed")},
        "custom_by_id": {c["id"]: c for c in custom_list if c.get("installed")},
        "passive_claude": passive_claude,
        "deepseek_key": str(secrets_map.get("deepseek") or "").strip(),
    }


def run_quota_probe_unlocked(plan: dict[str, Any]) -> dict[str, dict[str, Any]]:
    """Run official quota probes for Codex, official Claude, Antigravity, and Cursor."""
    cli_by_id = plan.get("cli_by_id") or {}
    custom_by_id = plan.get("custom_by_id") or {}
    passive_claude = plan.get("passive_claude")
    target_filter = str(plan.get("only_agent") or "").strip().lower()

    tasks: dict[str, Any] = {}
    if "codex" in cli_by_id and (not target_filter or target_filter == "codex"):
        exe = str(cli_by_id["codex"].get("path") or cli_by_id["codex"].get("executable") or "codex")
        tasks["codex"] = lambda e=exe: probe_codex(e)
    if "antigravity" in cli_by_id and (not target_filter or target_filter == "antigravity"):
        exe = str(cli_by_id["antigravity"].get("path") or cli_by_id["antigravity"].get("executable") or "agy")
        tasks["antigravity"] = lambda e=exe: probe_antigravity(e)
    if "claude" in cli_by_id and (not target_filter or target_filter == "claude"):
        exe = str(cli_by_id["claude"].get("path") or cli_by_id["claude"].get("executable") or "claude")
        tasks["claude"] = lambda e=exe, p=passive_claude: probe_claude(e, passive_data=p)
    if "cli:cursor_agent" in custom_by_id and (not target_filter or target_filter == "cli:cursor_agent"):
        exe = str(custom_by_id["cli:cursor_agent"].get("resolved_bin") or custom_by_id["cli:cursor_agent"].get("binary") or "agent")
        tasks["cli:cursor_agent"] = lambda e=exe: probe_cursor(e)

    results: dict[str, dict[str, Any]] = {}
    if tasks:
        with ThreadPoolExecutor(max_workers=min(4, len(tasks))) as pool:
            futs = {pool.submit(fn): aid for aid, fn in tasks.items()}
            for fut in as_completed(futs):
                aid = futs[fut]
                try:
                    val = fut.result()
                except Exception:
                    continue
                if isinstance(val, dict):
                    results[aid] = val
    return results


def commit_quota_snapshot(
    db,
    store_root: Path | str | None,
    plan: dict[str, Any],
    fresh: dict[str, dict[str, Any]],
) -> dict[str, Any]:
    ck = _cache_key(store_root)
    now_ts = int(time.time())
    with _CACHE_LOCK:
        prev = _MEM_CACHE.get(ck)
    if prev is None:
        prev = _load_persisted_snapshot(db)
    prev_map = prev.get("by_agent") if isinstance(prev, dict) and isinstance(prev.get("by_agent"), dict) else {}
    merged = _merge_preserving_valid(prev_map, fresh, partial=bool(plan.get("only_agent")))
    snap = _build_snapshot_payload(merged, updated_at=now_ts, refreshing=False)
    with _CACHE_LOCK:
        _MEM_CACHE[ck] = snap
    _save_persisted_snapshot(db, snap)
    return snap


def _collect_targets(db, store_root: Path | str | None, only_agent: str | None = None) -> dict[str, dict[str, Any]]:
    plan = prepare_quota_probe_plan(db, store_root, only_agent=only_agent)
    return run_quota_probe_unlocked(plan)


def _merge_preserving_valid(
    prev_map: dict[str, dict[str, Any]],
    fresh: dict[str, dict[str, Any]],
    *,
    partial: bool = False,
) -> dict[str, dict[str, Any]]:
    merged: dict[str, dict[str, Any]] = dict(prev_map) if partial else {}
    for aid, item in fresh.items():
        old = prev_map.get(aid)
        if (
            isinstance(old, dict)
            and old.get("supported")
            and not item.get("supported")
            and item.get("status") == "error"
        ):
            preserved = dict(old)
            preserved["error"] = item.get("error") or "刷新超时，暂显示上次结果"
            merged[aid] = preserved
        else:
            merged[aid] = item
    return merged


def refresh_agent_quotas(
    db,
    store_root: Path | str | None = None,
    *,
    agent_id: str | None = None,
) -> dict[str, Any]:
    """Synchronously refresh all (or one) agent quota and persist snapshot."""
    ck = _cache_key(store_root)
    now_ts = int(time.time())
    if _probe_disabled():
        existing = _load_persisted_snapshot(db) or _build_snapshot_payload({}, updated_at=now_ts)
        return existing

    fresh = _collect_targets(db, store_root, only_agent=agent_id)
    with _CACHE_LOCK:
        prev = _MEM_CACHE.get(ck)
    if prev is None:
        prev = _load_persisted_snapshot(db)
    prev_map = prev.get("by_agent") if isinstance(prev, dict) and isinstance(prev.get("by_agent"), dict) else {}
    merged = _merge_preserving_valid(prev_map, fresh, partial=bool(agent_id))
    snap = _build_snapshot_payload(merged, updated_at=now_ts, refreshing=False)
    with _CACHE_LOCK:
        _MEM_CACHE[ck] = snap
    _save_persisted_snapshot(db, snap)
    return snap


def _bg_refresh_worker(store_root: Path | str, ck: str, agent_id: str | None = None) -> None:
    try:
        db_file = Path(store_root) / "workbench.sqlite3"
        if not db_file.is_file():
            return
        conn = sqlite3.connect(str(db_file), timeout=5.0)
        conn.row_factory = sqlite3.Row
        try:
            plan = prepare_quota_probe_plan(conn, store_root, only_agent=agent_id)
            prev_db = _load_persisted_snapshot(conn)
        finally:
            conn.close()

        fresh = run_quota_probe_unlocked(plan)
        now_ts = int(time.time())
        with _CACHE_LOCK:
            prev = _MEM_CACHE.get(ck) or prev_db
        prev_map = prev.get("by_agent") if isinstance(prev, dict) and isinstance(prev.get("by_agent"), dict) else {}
        merged = _merge_preserving_valid(prev_map, fresh, partial=bool(agent_id))
        snap = _build_snapshot_payload(merged, updated_at=now_ts, refreshing=False)
        with _CACHE_LOCK:
            _MEM_CACHE[ck] = snap

        conn2 = sqlite3.connect(str(db_file), timeout=5.0)
        conn2.row_factory = sqlite3.Row
        try:
            conn2.execute("BEGIN IMMEDIATE")
            _save_persisted_snapshot(conn2, snap)
            conn2.commit()
        except sqlite3.OperationalError:
            try:
                conn2.rollback()
            except Exception:
                pass
        finally:
            conn2.close()
    except Exception:
        pass
    finally:
        with _CACHE_LOCK:
            _REFRESHING.discard(ck)


def schedule_background_refresh(store_root: Path | str | None, *, agent_id: str | None = None) -> bool:
    if not store_root or _probe_disabled():
        return False
    if ("unittest" in sys.modules or "pytest" in sys.modules) and str(os.getenv("APLIOT_QUOTA_ALLOW_BG_IN_TEST") or "") != "1":
        return False
    db_file = Path(store_root) / "workbench.sqlite3"
    if not db_file.is_file():
        return False
    ck = _cache_key(store_root)
    with _CACHE_LOCK:
        if ck in _REFRESHING:
            return False
        _REFRESHING.add(ck)
    t = threading.Thread(target=_bg_refresh_worker, args=(store_root, ck, agent_id), daemon=True, name="veeco-quota-refresh")
    t.start()
    return True


def notify_task_completed(store_root: Path | str | None, agent_id: str | None) -> None:
    """Debounced background refresh after a coding agent finishes a task."""
    aid = str(agent_id or "").strip().lower()
    if not aid or not store_root or _probe_disabled():
        return
    if aid not in ("codex", "antigravity", "claude"):
        return
    now_m = time.monotonic()
    last = _TASK_REFRESH_LAST.get(aid, 0.0)
    if now_m - last < 30.0:
        return
    _TASK_REFRESH_LAST[aid] = now_m
    schedule_background_refresh(store_root, agent_id=aid)


def get_agent_quotas(
    db,
    store_root: Path | str | None = None,
    *,
    trigger_bg_refresh: bool = True,
) -> dict[str, Any]:
    """Return cached agent quotas immediately; trigger async refresh when stale."""
    ck = _cache_key(store_root)
    with _CACHE_LOCK:
        snap = _MEM_CACHE.get(ck)
        is_ref = ck in _REFRESHING
    if snap is None:
        persisted = _load_persisted_snapshot(db)
        if persisted is not None:
            snap = persisted
            with _CACHE_LOCK:
                _MEM_CACHE[ck] = snap

    now_ts = int(time.time())
    stale = snap is None or (now_ts - int(snap.get("updated_at") or 0) >= CACHE_TTL_SECONDS)
    if stale and trigger_bg_refresh and store_root and not _probe_disabled():
        if schedule_background_refresh(store_root):
            is_ref = True

    if snap is None:
        return _build_snapshot_payload({}, updated_at=0, refreshing=is_ref)
    out = dict(snap)
    out["refreshing"] = bool(is_ref)
    return out


# ── Zero-I/O Runner Cooldown Tracker (for smart_routing & failover) ─────────
COOLDOWN_META_PREFIX = "runner_cooldown:"
_COOLDOWN_LOCK = threading.Lock()
_COOLDOWN_MEM: dict[tuple[str, str], dict[str, Any]] = {}


def _db_scope_key(db) -> str:
    if db is None:
        return "global"
    try:
        r = db.execute("PRAGMA database_list").fetchone()
        p = str(r[2] or "") if r else ""
        return p or f"mem:{id(db)}"
    except Exception:
        return "global"


def record_engine_cooldown(
    db,
    engine: str,
    seconds: float = 90.0,
    reason: str = "",
) -> dict[str, Any]:
    """Record a rate-limit / quota cooldown for an engine in memory and SQLite meta."""
    key = str(engine or "").strip().lower()
    if not key:
        return {}
    scope = _db_scope_key(db)
    dur = max(10.0, min(float(seconds or 90.0), 3600.0))
    until_ts = int(time.time() + dur)
    entry = {"engine": key, "until": until_ts, "reason": str(reason or "")[:200], "updated": int(time.time())}
    with _COOLDOWN_LOCK:
        _COOLDOWN_MEM[(scope, key)] = entry
    if db is not None:
        try:
            db.execute(
                "INSERT OR REPLACE INTO meta(key, value) VALUES(?, ?)",
                (COOLDOWN_META_PREFIX + key, json.dumps(entry, ensure_ascii=False)),
            )
        except Exception:
            pass
    return entry


def clear_engine_cooldown(db, engine: str) -> None:
    key = str(engine or "").strip().lower()
    if not key:
        return
    scope = _db_scope_key(db)
    with _COOLDOWN_LOCK:
        _COOLDOWN_MEM.pop((scope, key), None)
    if db is not None:
        try:
            db.execute("DELETE FROM meta WHERE key=?", (COOLDOWN_META_PREFIX + key,))
        except Exception:
            pass


def get_active_cooldowns(db=None) -> dict[str, dict[str, Any]]:
    """Return currently active engine cooldowns with zero subprocess/network calls."""
    now_ts = int(time.time())
    scope = _db_scope_key(db)
    active: dict[str, dict[str, Any]] = {}
    with _COOLDOWN_LOCK:
        expired = [k for k, v in _COOLDOWN_MEM.items() if int(v.get("until") or 0) <= now_ts]
        for k in expired:
            _COOLDOWN_MEM.pop(k, None)
        for (sc, eng), v in _COOLDOWN_MEM.items():
            if sc == scope:
                active[eng] = dict(v)
    if db is not None:
        try:
            from .store import meta_prefix_rows
            for row in meta_prefix_rows(db, COOLDOWN_META_PREFIX):
                mk = str(row.get("key") or "")
                mv = row.get("value")
                eng = mk.removeprefix(COOLDOWN_META_PREFIX).strip().lower()
                if not eng or eng in active:
                    continue
                try:
                    obj = json.loads(mv) if mv else {}
                except (ValueError, TypeError):
                    continue
                if isinstance(obj, dict) and int(obj.get("until") or 0) > now_ts:
                    active[eng] = obj
                    with _COOLDOWN_LOCK:
                        _COOLDOWN_MEM[(scope, eng)] = obj
        except Exception:
            pass
    return active


def is_engine_cooled_down(db, engine: str) -> bool:
    key = str(engine or "").strip().lower()
    if not key:
        return False
    return key in get_active_cooldowns(db)
