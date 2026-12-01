#!/bin/zsh
set -eu
umask 077
cd -- "${0:A:h}"
ready() { curl --noproxy '*' --silent --fail --max-time 2 http://127.0.0.1:8765/health >/dev/null; }
if ! ready; then
    mkdir -p .runtime
    nohup python3 app.py serve >> .runtime/service.log 2>&1 </dev/null &!
    for attempt in {1..30}; do
        if ready; then break; fi
        sleep 0.3
    done
fi
ready || { echo '工作台未启动，请查看 .runtime/service.log'; exit 1; }
python3 app.py desktop
open -a Safari .runtime/电脑入口.html
