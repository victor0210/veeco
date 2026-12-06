#!/bin/zsh
set -eu
cd -- "${0:A:h}"
PROJ="ios/VeecoMobile/VeecoMobile.xcodeproj"
if [[ ! -d "$PROJ" ]]; then
    echo "未找到 iOS 工程：$PROJ"
    exit 1
fi
open "$PROJ"
