#!/bin/zsh
set -eu
cd -- "${0:A:h}"
APP="macos/build/Veeco.app"
if [ ! -x "${APP}/Contents/MacOS/Veeco" ]; then
    zsh macos/ApliotApp/build.sh
fi
open "${APP}"
