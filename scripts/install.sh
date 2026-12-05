#!/usr/bin/env bash
set -euo pipefail

# Veeco fast desktop installer / updater with automatic mirror speed probe & SHA-256 verification.
# Usage:
#   curl -fsSL https://raw.githubusercontent.com/victor0210/veeco/master/scripts/install.sh | bash
#   curl -fsSL https://gh-proxy.com/https://raw.githubusercontent.com/victor0210/veeco/master/scripts/install.sh | bash -s -- --mirror gh-proxy

REPO="${VEECO_UPDATE_REPO:-victor0210/veeco}"
VERSION="latest"
MIRROR="auto"
FORMAT=""
DOWNLOAD_DIR="${VEECO_DOWNLOADS_DIR:-$HOME/Downloads}"
DRY_RUN=0

usage() {
  cat <<'EOF'
Veeco Desktop Installer & Fast Mirror Downloader

Options:
  --version <vX.Y.Z|latest>   Target release tag (default: latest)
  --mirror <id|https://...>   Mirror: auto (default), direct, gh-proxy, ghproxy-net, ghfast, or HTTPS prefix
  --format <dmg|appimage|deb> Preferred package format on Linux (default: AppImage)
  --dir <path>                Destination directory (default: ~/Downloads)
  --dry-run                   Resolve URLs, probe mirrors, and print selection without downloading
  -h, --help                  Show help
EOF
}

while [ "$#" -gt 0 ]; do
  case "$1" in
    --version) VERSION="${2:-latest}"; shift 2 ;;
    --mirror)  MIRROR="${2:-auto}"; shift 2 ;;
    --format)  FORMAT="${2:-}"; shift 2 ;;
    --dir)     DOWNLOAD_DIR="${2:-$HOME/Downloads}"; shift 2 ;;
    --dry-run) DRY_RUN=1; shift ;;
    -h|--help) usage; exit 0 ;;
    *) echo "[veeco-install] Unknown option: $1" >&2; usage >&2; exit 1 ;;
  esac
done

if ! command -v curl >/dev/null 2>&1; then
  echo "[veeco-install] ERROR: curl is required." >&2
  exit 1
fi
if ! command -v python3 >/dev/null 2>&1; then
  echo "[veeco-install] ERROR: python3 is required." >&2
  exit 1
fi

UNAME_S="$(uname -s)"
UNAME_M="$(uname -m)"
case "$UNAME_S" in
  Darwin) TARGET_OS="macos" ;;
  Linux)  TARGET_OS="linux" ;;
  *)
    echo "[veeco-install] Unsupported OS '$UNAME_S'. Visit https://github.com/$REPO/releases" >&2
    exit 1
    ;;
esac

case "$UNAME_M" in
  arm64|aarch64) TARGET_ARCH="arm64" ;;
  x86_64|amd64|x64) TARGET_ARCH="x64" ;;
  *) TARGET_ARCH="$UNAME_M" ;;
esac

mirror_prefix() {
  case "$1" in
    direct)      echo "" ;;
    gh-proxy)    echo "https://gh-proxy.com/" ;;
    ghproxy-net) echo "https://ghproxy.net/" ;;
    ghfast)      echo "https://ghfast.top/" ;;
    https://*)
      case "$1" in
        */) echo "$1" ;;
        *)  echo "$1/" ;;
      esac
      ;;
    *)
      echo "INVALID"
      ;;
  esac
}

apply_prefix() {
  local prefix="$1"
  local url="$2"
  if [ -z "$prefix" ]; then
    echo "$url"
  elif [[ "$prefix" == *"{url}"* ]]; then
    echo "${prefix//\{url\}/$url}"
  else
    echo "${prefix%/}/${url#/}"
  fi
}

if [ "$VERSION" = "latest" ]; then
  MANIFEST_BASE="https://github.com/${REPO}/releases/latest/download/latest.json"
  SUMS_BASE="https://github.com/${REPO}/releases/latest/download/SHA256SUMS.txt"
else
  TAG="$VERSION"
  [[ "$TAG" == v* ]] || TAG="v$TAG"
  MANIFEST_BASE="https://github.com/${REPO}/releases/download/${TAG}/latest.json"
  SUMS_BASE="https://github.com/${REPO}/releases/download/${TAG}/SHA256SUMS.txt"
fi

CHANNEL_IDS=()
if [ "$MIRROR" = "auto" ]; then
  echo "[veeco-install] Probing download mirrors for ${TARGET_OS}/${TARGET_ARCH}..."
  PROBED="$(
    python3 - "$MANIFEST_BASE" <<'PY'
import sys, time, urllib.request

target = sys.argv[1]
mirrors = [
    ("direct", ""),
    ("gh-proxy", "https://gh-proxy.com/"),
    ("ghproxy-net", "https://ghproxy.net/"),
    ("ghfast", "https://ghfast.top/"),
]

def probe(item):
    mid, pref = item
    url = (pref.rstrip("/") + "/" + target.lstrip("/")) if pref else target
    t0 = time.monotonic()
    for method, hdrs in (("HEAD", {}), ("GET", {"Range": "bytes=0-0"})):
        req = urllib.request.Request(url, method=method, headers={"User-Agent": "Veeco-Installer/1.0", **hdrs})
        try:
            with urllib.request.urlopen(req, timeout=4.0) as resp:
                if 200 <= resp.status < 400:
                    return (0, int((time.monotonic() - t0) * 1000), mid)
        except Exception:
            continue
    return (1, 99999, mid)

from concurrent.futures import ThreadPoolExecutor
with ThreadPoolExecutor(max_workers=4) as ex:
    rows = sorted(ex.map(probe, mirrors))
for ok_flag, ms, mid in rows:
    status = f"{ms}ms" if ok_flag == 0 else "unreachable"
    sys.stderr.write(f"  - {mid:12s}: {status}\n")
    print(mid)
PY
  )"
  while IFS= read -r line; do
    [ -n "$line" ] && CHANNEL_IDS+=("$line")
  done <<< "$PROBED"
else
  PFX="$(mirror_prefix "$MIRROR")"
  if [ "$PFX" = "INVALID" ]; then
    echo "[veeco-install] ERROR: Unsupported mirror '$MIRROR'. Use auto, direct, gh-proxy, ghproxy-net, ghfast, or https://..." >&2
    exit 1
  fi
  CHANNEL_IDS=("$MIRROR" "gh-proxy" "ghproxy-net" "ghfast" "direct")
fi

TMP_DIR="$(mktemp -d)"
trap 'rm -rf "$TMP_DIR"' EXIT

MANIFEST_FILE="$TMP_DIR/latest.json"
ACTIVE_MIRROR=""
for mid in "${CHANNEL_IDS[@]}"; do
  PFX="$(mirror_prefix "$mid")"
  [ "$PFX" = "INVALID" ] && continue
  M_URL="$(apply_prefix "$PFX" "$MANIFEST_BASE")"
  if curl -fsSL --connect-timeout 5 --max-time 15 "$M_URL" -o "$MANIFEST_FILE" 2>/dev/null; then
    if python3 -c "import json,sys; d=json.load(open(sys.argv[1])); assert isinstance(d.get('assets'), list)" "$MANIFEST_FILE" 2>/dev/null; then
      ACTIVE_MIRROR="$mid"
      break
    fi
  fi
done

if [ -z "$ACTIVE_MIRROR" ]; then
  echo "[veeco-install] ERROR: Could not fetch release manifest from any mirror ($MANIFEST_BASE)." >&2
  exit 1
fi

ASSET_INFO="$(
  python3 - "$MANIFEST_FILE" "$TARGET_OS" "$TARGET_ARCH" "$FORMAT" <<'PY'
import json, sys

manifest = json.load(open(sys.argv[1], encoding="utf-8"))
want_os, want_arch, want_fmt = sys.argv[2], sys.argv[3], sys.argv[4].lower()
assets = manifest.get("assets") or []

def score(a):
    name = str(a.get("name") or "")
    low = name.lower()
    aos = str(a.get("platform") or "")
    aarch = str(a.get("arch") or "")
    os_match = 1 if (aos == want_os or (want_os == "macos" and low.endswith(".dmg")) or (want_os == "linux" and low.endswith((".appimage", ".deb")))) else 0
    arch_match = 2 if aarch == want_arch else (1 if aarch in ("", "universal") else 0)
    fmt_match = 0
    if want_fmt:
        fmt_match = 5 if low.endswith("." + want_fmt) else 0
    elif want_os == "macos":
        fmt_match = 3 if low.endswith(".dmg") else 0
    elif want_os == "linux":
        fmt_match = 3 if low.endswith(".appimage") else (2 if low.endswith(".deb") else 0)
    return (os_match, fmt_match, arch_match)

ranked = sorted(assets, key=score, reverse=True)
if not ranked or score(ranked[0])[0] == 0:
    raise SystemExit(1)
best = ranked[0]
print(best["name"])
print(best["url"])
print(best.get("sha256") or "")
print(manifest.get("tag") or manifest.get("version") or "")
PY
)" || {
  echo "[veeco-install] ERROR: No matching installer found for ${TARGET_OS}/${TARGET_ARCH}." >&2
  exit 1
}

ASSET_NAME="$(echo "$ASSET_INFO" | sed -n '1p')"
ASSET_URL="$(echo "$ASSET_INFO" | sed -n '2p')"
EXPECTED_SHA="$(echo "$ASSET_INFO" | sed -n '3p')"
REL_TAG="$(echo "$ASSET_INFO" | sed -n '4p')"

if [ -z "$EXPECTED_SHA" ]; then
  SUMS_FILE="$TMP_DIR/SHA256SUMS.txt"
  PFX="$(mirror_prefix "$ACTIVE_MIRROR")"
  S_URL="$(apply_prefix "$PFX" "$SUMS_BASE")"
  if curl -fsSL --connect-timeout 5 --max-time 15 "$S_URL" -o "$SUMS_FILE" 2>/dev/null; then
    EXPECTED_SHA="$(python3 - "$SUMS_FILE" "$ASSET_NAME" <<'PY'
import pathlib, re, sys
txt = pathlib.Path(sys.argv[1]).read_text(encoding="utf-8", errors="replace")
want = sys.argv[2]
for line in txt.splitlines():
    m = re.match(r"^([0-9a-fA-F]{64})\s+\*?(.+?)\s*$", line.strip())
    if m and pathlib.Path(m.group(2)).name == want:
        print(m.group(1).lower())
        break
PY
    )"
  fi
fi

mkdir -p "$DOWNLOAD_DIR"
DEST_FILE="${DOWNLOAD_DIR%/}/${ASSET_NAME}"
PART_FILE="${DEST_FILE}.part"

if [ "$DRY_RUN" -eq 1 ]; then
  echo "[veeco-install] Dry run result:"
  echo "  release : ${REL_TAG}"
  echo "  asset   : ${ASSET_NAME}"
  echo "  mirror  : ${ACTIVE_MIRROR}"
  echo "  url     : $(apply_prefix "$(mirror_prefix "$ACTIVE_MIRROR")" "$ASSET_URL")"
  echo "  sha256  : ${EXPECTED_SHA:-unavailable}"
  echo "  dest    : ${DEST_FILE}"
  exit 0
fi

echo "[veeco-install] Downloading ${ASSET_NAME} (${REL_TAG})..."
DOWNLOADED_OK=0
for mid in "${CHANNEL_IDS[@]}"; do
  PFX="$(mirror_prefix "$mid")"
  [ "$PFX" = "INVALID" ] && continue
  DL_URL="$(apply_prefix "$PFX" "$ASSET_URL")"
  echo "[veeco-install] Channel '${mid}': ${DL_URL}"
  rm -f "$PART_FILE"
  if curl -fL --progress-bar --connect-timeout 8 --retry 2 "$DL_URL" -o "$PART_FILE"; then
    DOWNLOADED_OK=1
    break
  fi
  echo "[veeco-install] Mirror '${mid}' failed, trying next channel..." >&2
done

if [ "$DOWNLOADED_OK" -ne 1 ]; then
  rm -f "$PART_FILE"
  echo "[veeco-install] ERROR: Failed to download ${ASSET_NAME} from all mirrors." >&2
  exit 1
fi

ACTUAL_SHA=""
if command -v shasum >/dev/null 2>&1; then
  ACTUAL_SHA="$(shasum -a 256 "$PART_FILE" | awk '{print $1}')"
elif command -v sha256sum >/dev/null 2>&1; then
  ACTUAL_SHA="$(sha256sum "$PART_FILE" | awk '{print $1}')"
fi

if [ -n "$EXPECTED_SHA" ] && [ -n "$ACTUAL_SHA" ]; then
  ACTUAL_SHA_LC="$(printf '%s' "$ACTUAL_SHA" | tr '[:upper:]' '[:lower:]')"
  EXPECTED_SHA_LC="$(printf '%s' "$EXPECTED_SHA" | tr '[:upper:]' '[:lower:]')"
  if [ "$ACTUAL_SHA_LC" != "$EXPECTED_SHA_LC" ]; then
    rm -f "$PART_FILE"
    echo "[veeco-install] ERROR: SHA-256 mismatch! expected=$EXPECTED_SHA_LC actual=$ACTUAL_SHA_LC" >&2
    exit 1
  fi
  echo "[veeco-install] SHA-256 verified: $ACTUAL_SHA_LC"
fi

mv -f "$PART_FILE" "$DEST_FILE"
echo "[veeco-install] Saved to: $DEST_FILE"

if [ "$TARGET_OS" = "macos" ] && [[ "$DEST_FILE" == *.dmg ]]; then
  echo "[veeco-install] Next: open \"$DEST_FILE\" and drag Veeco.app into /Applications."
elif [ "$TARGET_OS" = "linux" ] && [[ "$DEST_FILE" == *.AppImage ]]; then
  chmod +x "$DEST_FILE"
  echo "[veeco-install] Next: run \"$DEST_FILE\""
elif [ "$TARGET_OS" = "linux" ] && [[ "$DEST_FILE" == *.deb ]]; then
  echo "[veeco-install] Next: sudo dpkg -i \"$DEST_FILE\""
fi
