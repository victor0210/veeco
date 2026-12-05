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
import pathlib
import re
import subprocess
import sys

mode = sys.argv[1]
root = pathlib.Path(".")

# 1. Forbidden files / directories & website/assets lock
if mode == "staged":
    files = subprocess.check_output(["git", "diff", "--cached", "--name-only", "--diff-filter=ACMR"], text=True).splitlines()
    deleted_or_changed = subprocess.check_output(["git", "diff", "--cached", "--name-only"], text=True).splitlines()
else:
    files = subprocess.check_output(["git", "ls-files"], text=True).splitlines()
    deleted_or_changed = subprocess.check_output(["git", "diff", "--name-only"], text=True).splitlines()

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

def check_lines(path_str: str, lines_iter):
    is_test_or_log = path_str.startswith("tests/") or path_str == "docs/产品工程记录.md"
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

# 5. veeco-dev-skill integrity check (frontmatter + relative links)
skill_dir = root / ".agents" / "skills" / "veeco-dev-skill"
skill_md = skill_dir / "SKILL.md"
if not skill_md.is_file():
    raise SystemExit("[skill] Missing .agents/skills/veeco-dev-skill/SKILL.md")
md_text = skill_md.read_text(encoding="utf-8")
if not (md_text.startswith("---\n") and "\nname: veeco-dev-skill\n" in md_text[:400]):
    raise SystemExit("[skill] Invalid YAML frontmatter in veeco-dev-skill/SKILL.md")
for md_file in [skill_md, *sorted((skill_dir / "references").glob("*.md"))]:
    content = md_file.read_text(encoding="utf-8")
    for link in re.findall(r"\[[^\]]+\]\(([^)#]+)(?:#[^)]*)?\)", content):
        if "://" in link or link.startswith("mailto:"):
            continue
        target = (md_file.parent / link).resolve()
        if not target.exists():
            raise SystemExit(f"[skill] Broken link in {md_file}: {link} -> {target}")

# 6. Staged static JS CSP / bare-<select> guard for NEW static files
if mode == "staged":
    for rel in files:
        if rel.startswith("static/") and rel.endswith(".js"):
            txt = (root / rel).read_text(encoding="utf-8")
            # Ensure no inline style="..." inside JS template strings in newly modified lines
            diff_txt = subprocess.check_output(["git", "diff", "--cached", "--unified=0", "--", rel], text=True)
            for ln in diff_txt.splitlines():
                if ln.startswith("+") and not ln.startswith("+++") and "csp: allow" not in ln:
                    if re.search(r"""\sstyle\s*=\s*["']""", ln):
                        raise SystemExit(f"[csp] Inline style attribute found in staged {rel}: {ln.strip()[:120]}")
                    if re.search(r"<select\b", ln) and "sr-only" not in ln and "richPicker" not in ln:
                        raise SystemExit(f"[ui] Bare <select> added in staged {rel}: {ln.strip()[:120]}")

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
  done < <(git diff --cached --name-only --diff-filter=ACMR -- 'static/*.js' 'desktop/electron/*.js' || true)
  if [ "${#STAGED_JS[@]}" -gt 0 ]; then
    for jf in "${STAGED_JS[@]}"; do
      node --check "$jf"
    done
    echo "[veeco-verify] Staged JS syntax: OK (${#STAGED_JS[@]} files)"
  fi
  exit 0
fi

# Full syntax checks (--quick / --ci / --ui)
python3 -m py_compile app.py mobile.py remote_access.py cf_tunnel.py workbench/*.py scripts/*.py
echo "[veeco-verify] Python syntax: OK"

for jf in static/*.js desktop/electron/*.js; do
  node --check "$jf"
done
echo "[veeco-verify] Frontend & Electron JS syntax: OK"

node --test tests/weekly_preview.test.cjs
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
