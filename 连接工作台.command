#!/bin/zsh
set -eu
cd -- "${0:A:h}"
if ! curl --silent --fail --max-time 2 http://127.0.0.1:8765/health >/dev/null; then
    mkdir -p -m 700 .runtime
    nohup python3 mobile.py >> .runtime/service.log 2>&1 </dev/null &!
    for attempt in {1..20}; do
        if curl --silent --fail --max-time 1 http://127.0.0.1:8765/health >/dev/null; then break; fi
        sleep 0.3
    done
fi
curl --silent --fail --max-time 2 http://127.0.0.1:8765/health >/dev/null || { echo '服务未启动，请查看 .runtime/service.log'; exit 1; }
if [[ -S "$HOME/Library/Application Support/Apliot/Tailscale/daemon.sock" ]] && python3 remote_access.py pair 2>/dev/null; then
    echo "已生成外出使用的 Tailscale 私网配对页"
else
    python3 mobile.py --pair-only
fi
open .runtime/配对.html
