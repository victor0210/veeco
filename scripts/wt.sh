#!/usr/bin/env bash
set -euo pipefail

# Veeco multi-person Git Worktree lifecycle helper.
# Default persistent root: sibling ../veeco-worktrees/<branch-slug> (override via VEECO_WT_ROOT).

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
REPO_FALLBACK="$(cd "$SCRIPT_DIR/.." && pwd)"

if git -C "$REPO_FALLBACK" rev-parse --git-common-dir >/dev/null 2>&1; then
  RAW_COMMON="$(git -C "$REPO_FALLBACK" rev-parse --git-common-dir)"
  if [[ "$RAW_COMMON" != /* ]]; then
    RAW_COMMON="$REPO_FALLBACK/$RAW_COMMON"
  fi
  COMMON_DIR="$(cd "$RAW_COMMON" && pwd)"
  MAIN_ROOT="$(cd "$COMMON_DIR/.." && pwd)"
else
  MAIN_ROOT="$REPO_FALLBACK"
fi

WT_ROOT="${VEECO_WT_ROOT:-$(dirname "$MAIN_ROOT")/veeco-worktrees}"
BRANCH_RE='^(feat|fix|ui|perf|refactor|test|docs|chore|ci|release|hotfix)/[a-z0-9][a-z0-9._/-]*$'

usage() {
  cat <<'EOF'
Usage: bash scripts/wt.sh <command> [args]

Commands:
  default-base                       Show highest feat/veeco-vX.Y.Z, falling back to dev/pc, origin/master, master
  new <branch> [base] [--no-fetch]   Create isolated worktree under ../veeco-worktrees/<slug> (see default-base)
  list                               List all active worktrees with clean/dirty and merge status
  env [branch-or-slug]               Print isolated runtime env vars & python3 app.py serve command
  land <branch>                      Merge a branch into local 'dev/pc' in main repo without deleting its worktree
  clean [--apply] [--include-dev]    Dry-run (default) or safely remove clean, merged worktrees (never removes dev/pc)

Environment:
  VEECO_WT_ROOT                      Override worktree root directory (default: ../veeco-worktrees)
EOF
}

slug_for_branch() {
  printf '%s' "$1" | tr '/' '-'
}

slot_for_slug() {
  python3 - "$1" <<'PY'
import hashlib, sys
h = int(hashlib.sha256(sys.argv[1].encode("utf-8")).hexdigest()[:8], 16)
print((h % 25) + 1)
PY
}

print_env_for_slug() {
  local slug="$1"
  local slot http_port cdp_offset data_dir
  slot="$(slot_for_slug "$slug")"
  http_port=$((8770 + slot))
  cdp_offset=$((slot * 50))
  data_dir="$WT_ROOT/.data/$slug"
  cat <<EOF
# Isolated runtime config for worktree '$slug' (slot $slot)
export APLIOT_DISABLE_LAN=1
export APLIOT_DISABLE_RELAY=1
export APLIOT_DISABLE_REMOTE_ACCESS=1
export APLIOT_DISABLE_UPDATE_CHECK=1
export APLIOT_BROWSER_PORT_OFFSET=$cdp_offset
# Launch command:
APLIOT_DISABLE_LAN=1 APLIOT_DISABLE_RELAY=1 APLIOT_DISABLE_REMOTE_ACCESS=1 APLIOT_DISABLE_UPDATE_CHECK=1 \\
APLIOT_BROWSER_PORT_OFFSET=$cdp_offset \\
  python3 app.py serve --port $http_port --data "$data_dir"
EOF
}

# VEECO-COLLAB-005. Inspect known refs only. "new" optionally fetches before this call.
default_base() {
  git -C "$MAIN_ROOT" for-each-ref --format='%(refname)' refs/heads refs/remotes/origin |
    python3 -c '
import re, sys
refs = set(sys.stdin.read().splitlines())
versions = []
for ref in refs:
    match = re.fullmatch(r"refs/(heads|remotes/origin)/(feat/veeco-v([0-9]+)\.([0-9]+)\.([0-9]+))", ref)
    if match:
        local = match[1] == "heads"
        version = tuple(map(int, match.groups()[2:]))
        versions.append((version, local, match[2] if local else "origin/" + match[2]))
if versions:
    print(max(versions)[2])
elif "refs/heads/dev/pc" in refs:
    print("dev/pc")
elif "refs/remotes/origin/master" in refs:
    print("origin/master")
else:
    print("master")
'
}

cmd_new() {
  local branch=""
  local base=""
  local no_fetch=0

  while [ "$#" -gt 0 ]; do
    case "$1" in
      --no-fetch) no_fetch=1 ;;
      -h|--help) usage; exit 0 ;;
      *)
        if [ -z "$branch" ]; then
          branch="$1"
        elif [ -z "$base" ]; then
          base="$1"
        else
          echo "[veeco-wt] Unexpected argument: $1" >&2
          exit 1
        fi
        ;;
    esac
    shift
  done

  if [ -z "$branch" ]; then
    echo "[veeco-wt] ERROR: branch name required. Example: make wt-new BRANCH=feat/ui-picker-fix" >&2
    exit 1
  fi

  if [ "$branch" = "master" ] || [ "$branch" = "main" ]; then
    echo "[veeco-wt] ERROR: refusing to create worktree on protected branch '$branch'." >&2
    exit 1
  fi

  if ! [[ "$branch" =~ $BRANCH_RE ]]; then
    echo "[veeco-wt] ERROR: invalid branch name '$branch'." >&2
    echo "  Expected: <type>/<scope>-<slug> (feat|fix|ui|perf|refactor|test|docs|chore|ci|release|hotfix)" >&2
    exit 1
  fi

  if [ "$no_fetch" -eq 0 ] && git -C "$MAIN_ROOT" remote get-url origin >/dev/null 2>&1; then
    if ! git -C "$MAIN_ROOT" fetch origin --prune >/dev/null 2>&1; then
      echo "[veeco-wt] WARN: git fetch origin failed (offline?); falling back to local refs." >&2
    fi
  fi

  local slug wt_dir origin_desc
  slug="$(slug_for_branch "$branch")"
  wt_dir="$WT_ROOT/$slug"
  mkdir -p "$WT_ROOT"

  if [ -e "$wt_dir" ]; then
    echo "[veeco-wt] ERROR: worktree directory already exists: $wt_dir" >&2
    exit 1
  fi

  if git -C "$MAIN_ROOT" show-ref --verify --quiet "refs/heads/$branch"; then
    git -C "$MAIN_ROOT" worktree add "$wt_dir" "$branch"
    origin_desc="existing branch"
  else
    if [ -z "$base" ]; then
      base="$(default_base)"
    fi
    git -C "$MAIN_ROOT" worktree add -b "$branch" "$wt_dir" "$base"
    origin_desc="base: $base"
  fi

  if [ -f "$wt_dir/scripts/setup-dev.sh" ]; then
    bash "$wt_dir/scripts/setup-dev.sh" --quiet
  fi

  echo "[veeco-wt] Created isolated worktree:"
  echo "  Path  : $wt_dir"
  echo "  Branch: $branch ($origin_desc)"
  echo ""
  print_env_for_slug "$slug"
  if [ -f "$wt_dir/desktop/electron/package.json" ] && [ ! -d "$wt_dir/desktop/electron/node_modules" ]; then
    echo ""
    echo "[veeco-wt] Note: desktop/electron/node_modules is not installed in this worktree."
    echo "  Run 'npm --prefix desktop/electron ci' inside the worktree only if you build Electron."
  fi
}

cmd_list() {
  python3 - "$MAIN_ROOT" <<'PY'
import pathlib, subprocess, sys

main_root = pathlib.Path(sys.argv[1]).resolve()

def git(cwd, *args):
    return subprocess.run(["git", "-C", str(cwd), *args], text=True, capture_output=True, check=False)

base_ref = "origin/master"
if git(main_root, "rev-parse", "--verify", "--quiet", base_ref).returncode != 0:
    base_ref = "master"
has_dev_pc = git(main_root, "show-ref", "--verify", "--quiet", "refs/heads/dev/pc").returncode == 0

raw = git(main_root, "worktree", "list", "--porcelain").stdout
entries = []
cur = {}
for line in raw.splitlines():
    if not line.strip():
        if cur:
            entries.append(cur)
            cur = {}
        continue
    k, _, v = line.partition(" ")
    cur[k] = v
if cur:
    entries.append(cur)

rows = []
for e in entries:
    wt_path = pathlib.Path(e["worktree"]).resolve()
    is_main = wt_path == main_root
    branch_ref = e.get("branch", "")
    branch = branch_ref.removeprefix("refs/heads/") if branch_ref else "(detached)"
    st = git(wt_path, "status", "--porcelain").stdout.strip()
    state = "dirty" if st else "clean"
    ab = git(wt_path, "rev-list", "--left-right", "--count", f"{base_ref}...HEAD")
    if ab.returncode == 0 and len(ab.stdout.split()) == 2:
        behind, ahead = ab.stdout.split()
        sync = f"+{ahead}/-{behind}"
    else:
        sync = "-"
    if is_main:
        merged = "dev-local" if branch == "dev/pc" else "main"
    elif branch in ("master", "main", "dev/pc"):
        merged = "protected"
    else:
        m = git(main_root, "merge-base", "--is-ancestor", e.get("HEAD", ""), base_ref)
        if m.returncode == 0:
            merged = "merged"
        elif has_dev_pc and git(main_root, "merge-base", "--is-ancestor", e.get("HEAD", ""), "dev/pc").returncode == 0:
            merged = "in-dev/pc"
        else:
            merged = "open"
    dt = git(wt_path, "log", "-1", "--format=%cs").stdout.strip() or "-"
    rows.append((branch, state, sync, merged, dt, str(wt_path)))

headers = ("BRANCH", "STATE", f"VS {base_ref}", "STATUS", "UPDATED", "PATH")
widths = [max(len(headers[i]), *(len(r[i]) for r in rows)) for i in range(len(headers))] if rows else [len(h) for h in headers]
fmt = "  ".join(f"{{:<{w}}}" for w in widths)
print(fmt.format(*headers))
print("  ".join("-" * w for w in widths))
for r in rows:
    print(fmt.format(*r))
PY
}

cmd_env() {
  local target="${1:-}"
  if [ -z "$target" ]; then
    target="$(git symbolic-ref --short HEAD 2>/dev/null || basename "$PWD")"
  fi
  local slug
  slug="$(slug_for_branch "$target")"
  print_env_for_slug "$slug"
}

cmd_land() {
  local branch="${1:-}"
  if [ -z "$branch" ]; then
    echo "[veeco-wt] ERROR: branch name required. Example: make wt-land BRANCH=ui/artifact-thumb-lightbox" >&2
    exit 1
  fi
  if [ "$branch" = "dev/pc" ] || [ "$branch" = "master" ] || [ "$branch" = "main" ]; then
    echo "[veeco-wt] ERROR: refusing to land protected/integration branch '$branch'." >&2
    exit 1
  fi
  if ! git -C "$MAIN_ROOT" show-ref --verify --quiet "refs/heads/$branch"; then
    echo "[veeco-wt] ERROR: local branch '$branch' not found." >&2
    exit 1
  fi
  if [ -n "$(git -C "$MAIN_ROOT" status --porcelain --untracked-files=no)" ]; then
    echo "[veeco-wt] ERROR: main worktree ($MAIN_ROOT) has uncommitted tracked changes; commit or stash first." >&2
    exit 1
  fi
  if git -C "$MAIN_ROOT" show-ref --verify --quiet refs/heads/dev/pc; then
    local cur_branch
    cur_branch="$(git -C "$MAIN_ROOT" symbolic-ref --short HEAD 2>/dev/null || true)"
    if [ "$cur_branch" != "dev/pc" ]; then
      git -C "$MAIN_ROOT" switch dev/pc
    fi
  else
    git -C "$MAIN_ROOT" switch -c dev/pc master
  fi
  git -C "$MAIN_ROOT" merge --no-ff "$branch" -m "chore(dev): merge $branch into dev/pc"
  echo "[veeco-wt] Merged '$branch' into local 'dev/pc' (worktree preserved)."
}

cmd_clean() {
  local apply=0
  local include_dev=0
  for arg in "$@"; do
    case "$arg" in
      --apply) apply=1 ;;
      --dry-run) apply=0 ;;
      --include-dev) include_dev=1 ;;
      -h|--help) usage; exit 0 ;;
      *) echo "[veeco-wt] Unknown clean option: $arg" >&2; exit 1 ;;
    esac
  done

  python3 - "$MAIN_ROOT" "$PWD" "$apply" "$include_dev" <<'PY'
import pathlib, subprocess, sys

main_root = pathlib.Path(sys.argv[1]).resolve()
cwd = pathlib.Path(sys.argv[2]).resolve()
apply = sys.argv[3] == "1"
include_dev = sys.argv[4] == "1"

def git(c, *args):
    return subprocess.run(["git", "-C", str(c), *args], text=True, capture_output=True, check=False)

base_ref = "origin/master"
if git(main_root, "rev-parse", "--verify", "--quiet", base_ref).returncode != 0:
    base_ref = "master"
has_dev_pc = git(main_root, "show-ref", "--verify", "--quiet", "refs/heads/dev/pc").returncode == 0

raw = git(main_root, "worktree", "list", "--porcelain").stdout
entries = []
cur = {}
for line in raw.splitlines():
    if not line.strip():
        if cur:
            entries.append(cur)
            cur = {}
        continue
    k, _, v = line.partition(" ")
    cur[k] = v
if cur:
    entries.append(cur)

candidates = []
skipped = []
for e in entries:
    wt_path = pathlib.Path(e["worktree"]).resolve()
    if wt_path == main_root:
        continue
    branch_ref = e.get("branch", "")
    branch = branch_ref.removeprefix("refs/heads/") if branch_ref else ""
    if cwd == wt_path or wt_path in cwd.parents:
        skipped.append((branch or "(detached)", str(wt_path), "current working directory"))
        continue
    if branch in ("master", "main", "dev/pc"):
        skipped.append((branch, str(wt_path), "protected branch"))
        continue
    if git(wt_path, "status", "--porcelain").stdout.strip():
        skipped.append((branch or "(detached)", str(wt_path), "uncommitted changes (dirty)"))
        continue
    head_sha = e.get("HEAD", "")
    in_base = bool(head_sha) and git(main_root, "merge-base", "--is-ancestor", head_sha, base_ref).returncode == 0
    in_dev = include_dev and has_dev_pc and bool(head_sha) and git(main_root, "merge-base", "--is-ancestor", head_sha, "dev/pc").returncode == 0
    if not (in_base or in_dev):
        skipped.append((branch or "(detached)", str(wt_path), f"not merged into {base_ref}"))
        continue
    candidates.append((branch, wt_path))

mode = "APPLY" if apply else "DRY-RUN"
print(f"[veeco-wt] clean ({mode}, base={base_ref})")
for b, p, reason in skipped:
    print(f"  skip   {b:32s} {p}  ({reason})")
if not candidates:
    print("  No clean, merged worktrees to remove.")
    sys.exit(0)

for b, wt_path in candidates:
    if not apply:
        print(f"  would remove worktree: {wt_path} (branch: {b or 'detached'})")
    else:
        rm = git(main_root, "worktree", "remove", str(wt_path))
        if rm.returncode != 0:
            print(f"  ERROR removing {wt_path}: {rm.stderr.strip()}", file=sys.stderr)
            sys.exit(1)
        print(f"  removed worktree: {wt_path}")
        if b:
            bd = git(main_root, "branch", "-d", b)
            if bd.returncode == 0:
                print(f"  deleted merged branch: {b}")
            else:
                print(f"  kept branch {b}: {bd.stderr.strip()}")

if apply:
    git(main_root, "worktree", "prune")
else:
    print("\nRun 'bash scripts/wt.sh clean --apply' (or 'make wt-clean APPLY=1') to execute.")
PY
}

CMD="${1:-help}"
shift || true
case "$CMD" in
  default-base) default_base ;;
  new) cmd_new "$@" ;;
  list) cmd_list "$@" ;;
  env) cmd_env "$@" ;;
  land) cmd_land "$@" ;;
  clean) cmd_clean "$@" ;;
  -h|--help|help) usage ;;
  *) echo "[veeco-wt] Unknown command: $CMD" >&2; usage; exit 1 ;;
esac
