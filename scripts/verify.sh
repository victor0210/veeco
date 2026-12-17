#!/usr/bin/env bash
set -euo pipefail

ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
cd "$ROOT"

MODE="ci"
for arg in "$@"; do
  case "$arg" in
    --staged) MODE="staged" ;;
    --quick) MODE="quick" ;;
    --ci) MODE="ci" ;;
    --ui) MODE="ui" ;;
    -h|--help)
      echo "Usage: bash scripts/verify.sh [--staged | --quick | --ci | --ui]"
      exit 0
      ;;
    *)
      echo "Unknown option: $arg" >&2
      exit 1
      ;;
  esac
done

echo "[veeco-verify] Mode: $MODE"

python3 - "$MODE" <<'PY'
import json
import os
import pathlib
import re
import subprocess
import sys

mode = sys.argv[1]
root = pathlib.Path(".")

# 1. Forbidden files / directories & website/assets lock
if mode == "staged":
    files = subprocess.check_output(["git", "diff", "--cached", "--name-only", "--diff-filter=ACMR"], text=True).splitlines()
else:
    files = subprocess.check_output(["git", "ls-files"], text=True).splitlines()

forbidden_prefixes = (".runtime/", "desktop/electron/node_modules/", "desktop/electron/dist/", "macos/build/")
forbidden_patterns = (re.compile(r"\.sqlite3?(?:-wal|-shm)?$"), re.compile(r"(?:^|/)xcuserdata(?:/|$)"), re.compile(r"\.xcuserstate$"))

for rel in files:
    if rel.startswith(forbidden_prefixes) or any(pat.search(rel) for pat in forbidden_patterns):
        raise SystemExit(f"[hygiene] Forbidden tracked/staged file: {rel}")

# Ensure website/assets/ is untouched
if mode == "staged":
    wa_diff = subprocess.check_output(["git", "diff", "--cached", "--name-only", "--", "website/assets"], text=True).strip()
else:
    wa_diff = subprocess.check_output(["git", "diff", "--name-only", "--", "website/assets"], text=True).strip()
if wa_diff:
    raise SystemExit(f"[hygiene] website/assets/ must NEVER be modified:\n{wa_diff}")

# 2. Scan staged additions (or non-test tracked files) for secrets & hardcoded personal /Users/<name>/ paths
secret_re = re.compile(r"(?:sk-(?:ant|proj)-[A-Za-z0-9_-]{18,}|ghp_[A-Za-z0-9]{20,}|github_pat_[A-Za-z0-9_]{20,}|AIzaSy[A-Za-z0-9_-]{20,})")
user_path_re = re.compile(r"/Users/([A-Za-z0-9._-]+)")
allowed_users = {"demo", "alice", "bob", "example", "runner", "user", "test", "you"}
legacy_exempt_logs = {"docs/engineering-logs/archive-2026-11-12.md"}

def check_lines(path_str: str, lines_iter):
    is_test_or_log = path_str.startswith("tests/") or path_str in legacy_exempt_logs
    for lineno, line in lines_iter:
        if "hygiene: allow" in line:
            continue
        if secret_re.search(line) and not any(tok in line.lower() for tok in ("demo", "synthetic", "example", "fixture", "placeholder", "fake")):
            raise SystemExit(f"[hygiene] Potential secret in {path_str}:{lineno}")
        if not is_test_or_log:
            m = user_path_re.search(line)
            if m and m.group(1) not in allowed_users and not set(m.group(1)) <= {"."}:
                raise SystemExit(f"[hygiene] Personal macOS path '/Users/{m.group(1)}' in {path_str}:{lineno} (use '/Users/demo/...' or '~')")

if mode == "staged":
    for rel in files:
        p = root / rel
        if not p.is_file():
            continue
        try:
            diff_txt = subprocess.check_output(["git", "diff", "--cached", "--unified=0", "--", rel], text=True)
        except subprocess.CalledProcessError:
            continue
        added = []
        for ln in diff_txt.splitlines():
            if ln.startswith("+") and not ln.startswith("+++"):
                added.append((0, ln[1:]))
        check_lines(rel, added)
else:
    for rel in files:
        if rel.startswith(("docs/设计审查/", "docs/验收/", "website/assets/")):
            continue
        p = root / rel
        if not p.is_file() or p.suffix in (".png", ".jpg", ".jpeg", ".webp", ".icns", ".ico", ".woff2", ".pdf"):
            continue
        try:
            txt = p.read_text(encoding="utf-8")
        except Exception:
            continue
        check_lines(rel, enumerate(txt.splitlines(), 1))

# 3. Triple static whitelist parity (static/index.html <-> workbench/server.py, remote_access.py, cf_tunnel.py)
idx = (root / "static" / "index.html").read_text(encoding="utf-8")
refs = sorted(set(re.findall(r'(?:src|href)="(/[^"]+)"', idx)))
for mod_path in ("workbench/server.py", "remote_access.py", "cf_tunnel.py"):
    txt = (root / mod_path).read_text(encoding="utf-8")
    missing = [r for r in refs if r not in txt]
    if missing:
        raise SystemExit(f"[whitelist] {mod_path} missing static routes referenced in static/index.html: {missing}")

# 4. Version SSOT parity (VERSION == package.json == Info.plist)
ver_file = (root / "VERSION")
if ver_file.is_file():
    ver = ver_file.read_text(encoding="utf-8").strip()
    pkg = json.loads((root / "desktop" / "electron" / "package.json").read_text(encoding="utf-8"))
    if pkg.get("version") != ver:
        raise SystemExit(f"[version] VERSION ({ver}) != desktop/electron/package.json ({pkg.get('version')})")
    plist = (root / "macos" / "ApliotApp" / "Info.plist").read_text(encoding="utf-8")
    pm = re.search(r"<key>CFBundleShortVersionString</key>\s*<string>([^<]+)</string>", plist)
    if not pm or pm.group(1).strip() != ver:
        raise SystemExit(f"[version] VERSION ({ver}) != macos/ApliotApp/Info.plist ({pm.group(1) if pm else 'missing'})")

# 5. veeco-dev-skill single-entry integrity check (frontmatter, relative links, tool symlinks & no legacy entries)
skill_name = "veeco-dev-skill"
skills_root = root / ".agents" / "skills"
skill_dir = skills_root / skill_name
skill_md = skill_dir / "SKILL.md"
if not skill_md.is_file():
    raise SystemExit(f"[skill] Missing .agents/skills/{skill_name}/SKILL.md")
md_text = skill_md.read_text(encoding="utf-8")
if not (md_text.startswith("---\n") and f"\nname: {skill_name}\n" in md_text[:400]):
    raise SystemExit(f"[skill] Invalid YAML frontmatter in {skill_name}/SKILL.md")
ref_dir = skill_dir / "references"
md_files = [skill_md, *(sorted(ref_dir.glob("*.md")) if ref_dir.is_dir() else [])]
for md_file in md_files:
    content = md_file.read_text(encoding="utf-8")
    for link in re.findall(r"\[[^\]]+\]\(([^)#]+)(?:#[^)]*)?\)", content):
        if "://" in link or link.startswith("mailto:"):
            continue
        target = (md_file.parent / link).resolve()
        if not target.exists():
            raise SystemExit(f"[skill] Broken link in {md_file}: {link} -> {target}")
expected_skill_dir = skill_dir.resolve()
for tool_link in (
    root / ".claude" / "skills" / skill_name,
    root / ".codex" / "skills" / skill_name,
    root / ".gemini" / "skills" / skill_name,
):
    if not tool_link.exists() or tool_link.resolve() != expected_skill_dir:
        raise SystemExit(f"[skill] Broken or mismatched symlink: {tool_link} (expected -> {expected_skill_dir})")
for legacy in ("veeco-dev-goal-skill", "veeco-skill"):
    for stale_path in (
        skills_root / legacy,
        root / ".claude" / "skills" / legacy,
        root / ".codex" / "skills" / legacy,
        root / ".gemini" / "skills" / legacy,
    ):
        if stale_path.exists() or stale_path.is_symlink():
            raise SystemExit(f"[skill] Legacy skill entry must stay removed (use veeco-dev-skill): {stale_path}")

# 6. Diff-based CSP (inline style, data:/blob: URLs) & bare-<select> guard (--staged and --ci)
comment_re = re.compile(r"^\s*(?://|\*|/\*)")
inline_style_re = re.compile(r"""(?<![,\(\{])\sstyle\s*=\s*["']""", re.IGNORECASE)
js_style_decl_re = re.compile(r"""\b(?:const|let|var)\s+style\s*=""")
js_style_param_re = re.compile(r"""\(\s*style\s*=\s*["']""")
data_blob_re = re.compile(r"""["'`]\s*(?:data|blob):""", re.IGNORECASE)
bare_select_re = re.compile(r"<select\b", re.IGNORECASE)
select_allow_tokens = ("sr-only", "richPicker", "select: allow", "select: richPicker")

def is_browser_js(rel: str) -> bool:
    return (rel.startswith("static/") or rel.startswith("extensions/veeco-tab-bridge/")) and rel.endswith(".js")

def check_csp_diff(rel: str, diff_txt: str, label: str):
    for ln in diff_txt.splitlines():
        if not ln.startswith("+") or ln.startswith("+++"):
            continue
        body = ln[1:]
        if comment_re.match(body):
            continue
        if "csp: allow" not in body:
            if inline_style_re.search(body) and not js_style_decl_re.search(body) and not js_style_param_re.search(body):
                raise SystemExit(f"[csp] Inline style attribute found in {label} {rel}: {body.strip()[:120]}")
            if data_blob_re.search(body):
                raise SystemExit(f"[csp] Disallowed data:/blob: URL found in {label} {rel}: {body.strip()[:120]}")
        if bare_select_re.search(body) and not any(tok in body for tok in select_allow_tokens):
            raise SystemExit(f"[ui] Bare <select> added in {label} {rel}: {body.strip()[:120]}")

if mode == "staged":
    for rel in files:
        if is_browser_js(rel):
            diff_txt = subprocess.check_output(["git", "diff", "--cached", "--unified=0", "--", rel], text=True)
            check_csp_diff(rel, diff_txt, "staged")
elif mode in ("ci", "ui"):
    diff_base = os.environ.get("VEECO_DIFF_BASE", "").strip()
    if not diff_base:
        probe = subprocess.run(["git", "rev-parse", "--verify", "--quiet", "origin/master"], stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
        if probe.returncode == 0:
            diff_base = "origin/master"
    if diff_base:
        mb = subprocess.run(["git", "merge-base", diff_base, "HEAD"], capture_output=True, text=True)
        if mb.returncode == 0 and mb.stdout.strip():
            base_sha = mb.stdout.strip()
            changed = subprocess.check_output(
                ["git", "diff", "--name-only", "--diff-filter=ACMR", base_sha],
                text=True,
            ).splitlines()
            for rel in changed:
                if is_browser_js(rel):
                    diff_txt = subprocess.check_output(["git", "diff", base_sha, "--unified=0", "--", rel], text=True)
                    check_csp_diff(rel, diff_txt, f"diff({diff_base})")

print("[veeco-verify] Hygiene, whitelist parity, version sync & skill integrity: OK")
PY

if [ "$MODE" = "staged" ]; then
  STAGED_PY=()
  while IFS= read -r f; do
    [ -n "$f" ] && [ -f "$f" ] && STAGED_PY+=("$f")
  done < <(git diff --cached --name-only --diff-filter=ACMR -- '*.py' || true)
  if [ "${#STAGED_PY[@]}" -gt 0 ]; then
    python3 -m py_compile "${STAGED_PY[@]}"
    echo "[veeco-verify] Staged Python syntax: OK (${#STAGED_PY[@]} files)"
  fi
  STAGED_JS=()
  while IFS= read -r f; do
    [ -n "$f" ] && [ -f "$f" ] && STAGED_JS+=("$f")
  done < <(git diff --cached --name-only --diff-filter=ACMR -- 'static/*.js' 'desktop/electron/*.js' 'extensions/veeco-tab-bridge/*.js' 'relay/*.mjs' 'org-hub/*.mjs' || true)
  if [ "${#STAGED_JS[@]}" -gt 0 ]; then
    for jf in "${STAGED_JS[@]}"; do
      node --check "$jf"
    done
    echo "[veeco-verify] Staged JS/MJS syntax: OK (${#STAGED_JS[@]} files)"
  fi
  # Run behavioral replays locally even when a change never reaches remote CI.
  if [ -f tests/test_routing_replay.py ] && ! git diff --cached --quiet -- \
      tests/routing_replay tests/test_routing_replay.py \
      workbench/{agent_core,bot_group,bot_hub,composer_models,harness,learning,line_routing,project_inspection,secretary_pulse,server,smart_routing,store,uploads}.py \
      static/{app,bot}.js 'ios/**/VeecoAPIClient.swift' 'ios/**/WorkbenchStore.swift' \
      'android/**/VeecoAPIClient.kt' 'android/**/WorkbenchStore.kt'; then
    PYTHONPATH=. python3 -B tests/test_routing_replay.py --summary
  fi
  exit 0
fi

# Full syntax checks (--quick / --ci / --ui)
PY_FILES=(app.py mobile.py remote_access.py cf_tunnel.py)
while IFS= read -r pf; do
  [ -n "$pf" ] && PY_FILES+=("$pf")
done < <(find workbench scripts -name '*.py' -type f | sort)
python3 -m py_compile "${PY_FILES[@]}"
echo "[veeco-verify] Python syntax: OK (${#PY_FILES[@]} files)"

JS_COUNT=0
for jf in static/*.js desktop/electron/*.js extensions/veeco-tab-bridge/*.js relay/*.mjs org-hub/*.mjs; do
  [ -f "$jf" ] || continue
  node --check "$jf"
  JS_COUNT=$((JS_COUNT + 1))
done
echo "[veeco-verify] Frontend, Electron, Extension, Relay & Org Hub JS/MJS syntax: OK (${JS_COUNT} files)"

for tf in tests/*.test.cjs; do
  [ -f "$tf" ] || continue
  node --test "$tf"
done
node --test relay/relay.test.mjs
if [ -f org-hub/hub.test.mjs ]; then
  node --test org-hub/hub.test.mjs
fi
echo "[veeco-verify] Node tests: OK"

if [ "$MODE" = "quick" ]; then
  exit 0
fi

PYTHONPATH=. APLIOT_DISABLE_REMOTE_ACCESS=1 APLIOT_DISABLE_UPDATE_CHECK=1 python3 -m unittest discover -s tests -v
echo "[veeco-verify] Python unittest suite: OK"

if [ "$MODE" = "ui" ]; then
  APLIOT_UI_SCREENSHOTS="${APLIOT_UI_SCREENSHOTS:-/tmp/veeco-ui-shots}" PYTHONPATH=. python3 tests/ui_smoke.py
  if [ -f "tests/verify_app_update_ui.py" ]; then
    PYTHONPATH=. python3 tests/verify_app_update_ui.py
  fi
  echo "[veeco-verify] UI E2E suite: OK"
fi
