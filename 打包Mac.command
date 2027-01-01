#!/bin/bash
set -euo pipefail
cd "$(dirname "$0")"
export PATH="/opt/homebrew/bin:/usr/local/bin:$PATH"
unset PYTHONHOME PYTHONPATH
if [[ ! -x .venv/bin/python ]]; then
    echo "请先按 docs/macos.md 准备本机打包环境。" >&2
    exit 1
fi
exec .venv/bin/python -IBu desktop/mac/local_dmg.py "$@"
