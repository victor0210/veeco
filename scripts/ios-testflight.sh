#!/usr/bin/env bash
set -euo pipefail

ROOT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
PROJ="$ROOT_DIR/ios/VeecoMobile/VeecoMobile.xcodeproj"
SCHEME="VeecoMobile"
OUT_DIR="$ROOT_DIR/ios/build"

export DEVELOPER_DIR="${DEVELOPER_DIR:-/Applications/Xcode.app/Contents/Developer}"

if [ ! -d "$DEVELOPER_DIR" ]; then
  echo "Xcode 未安装在 $DEVELOPER_DIR" >&2
  exit 1
fi

CMD="${1:-sim-build}"
BUNDLE_ID="${VEECO_IOS_BUNDLE_ID:-com.veeco.mobile}"
TEAM_ID="${VEECO_APPLE_TEAM_ID:-}"
BUILD_NUM="${VEECO_IOS_BUILD_NUMBER:-$(date +%Y%m%d%H%M)}"

case "$CMD" in
  sim-build)
    mkdir -p "$OUT_DIR/derived"
    xcodebuild \
      -project "$PROJ" \
      -scheme "$SCHEME" \
      -configuration Debug \
      -sdk iphonesimulator \
      -destination "generic/platform=iOS Simulator" \
      -derivedDataPath "$OUT_DIR/derived" \
      CODE_SIGNING_ALLOWED=NO \
      build
    echo "Simulator build succeeded: $OUT_DIR/derived/Build/Products/Debug-iphonesimulator/Veeco.app"
    ;;

  archive)
    if [ -z "$TEAM_ID" ]; then
      echo "请先设置 VEECO_APPLE_TEAM_ID（Apple Developer 10 位 Team ID）后再打包 TestFlight。" >&2
      echo "示例：VEECO_APPLE_TEAM_ID=XXXXXXXXXX VEECO_IOS_BUNDLE_ID=com.yourname.veeco ./scripts/ios-testflight.sh archive" >&2
      exit 2
    fi
    mkdir -p "$OUT_DIR/export"
    ARCHIVE_PATH="$OUT_DIR/VeecoMobile.xcarchive"
    rm -rf "$ARCHIVE_PATH" "$OUT_DIR/export"
    mkdir -p "$OUT_DIR/export"

    xcodebuild \
      -project "$PROJ" \
      -scheme "$SCHEME" \
      -configuration Release \
      -sdk iphoneos \
      -destination "generic/platform=iOS" \
      -archivePath "$ARCHIVE_PATH" \
      DEVELOPMENT_TEAM="$TEAM_ID" \
      PRODUCT_BUNDLE_IDENTIFIER="$BUNDLE_ID" \
      CURRENT_PROJECT_VERSION="$BUILD_NUM" \
      -allowProvisioningUpdates \
      archive

    cat > "$OUT_DIR/ExportOptions.plist" <<EOF
<?xml version="1.0" encoding="UTF-8"?>
<!DOCTYPE plist PUBLIC "-//Apple//DTD PLIST 1.0//EN" "http://www.apple.com/DTDs/PropertyList-1.0.dtd">
<plist version="1.0">
<dict>
  <key>method</key>
  <string>app-store-connect</string>
  <key>signingStyle</key>
  <string>automatic</string>
  <key>teamID</key>
  <string>${TEAM_ID}</string>
  <key>uploadSymbols</key>
  <true/>
</dict>
</plist>
EOF

    xcodebuild \
      -exportArchive \
      -archivePath "$ARCHIVE_PATH" \
      -exportPath "$OUT_DIR/export" \
      -exportOptionsPlist "$OUT_DIR/ExportOptions.plist" \
      -allowProvisioningUpdates

    echo "TestFlight IPA exported to $OUT_DIR/export"
    ;;

  upload)
    IPA_PATH="$(find "$OUT_DIR/export" -name "*.ipa" -type f | head -n 1 || true)"
    if [ -z "$IPA_PATH" ]; then
      echo "未找到 IPA，请先运行 ./scripts/ios-testflight.sh archive" >&2
      exit 2
    fi
    if [ -z "${ASC_KEY_ID:-}" ] || [ -z "${ASC_ISSUER_ID:-}" ]; then
      echo "请设置 ASC_KEY_ID 与 ASC_ISSUER_ID（私钥放入 ~/.appstoreconnect/private_keys/AuthKey_<KEY_ID>.p8），或直接在 Xcode Organizer 上传 $IPA_PATH" >&2
      exit 2
    fi
    xcrun altool --upload-app -f "$IPA_PATH" -t ios --apiKey "$ASC_KEY_ID" --apiIssuer "$ASC_ISSUER_ID"
    ;;

  *)
    echo "用法: $0 {sim-build|archive|upload}" >&2
    exit 1
    ;;
esac
