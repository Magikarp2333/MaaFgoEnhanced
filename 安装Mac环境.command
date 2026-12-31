#!/bin/bash
set -euo pipefail
cd "$(dirname "$0")"
export PATH="/opt/homebrew/bin:/usr/local/bin:$HOME/.cargo/bin:$PATH"
unset PYTHONHOME PYTHONPATH
if [[ "$(uname -s)" != Darwin ]]; then
    echo "请在 macOS 上运行。" >&2
    exit 1
fi
if [[ $# -gt 1 || ( $# -eq 1 && "$1" != --mxu && "$1" != --offline ) ]]; then
    echo "用法：./安装Mac环境.command [--offline | --mxu]" >&2
    exit 2
fi
tools=(python3.12 adb git xcrun)
if [[ "${1:-}" == --mxu ]]; then
    tools+=(node npm npx cargo rustc)
fi
for tool in "${tools[@]}"; do
    if ! command -v "$tool" >/dev/null; then
        echo "缺少 $tool。请按 docs/macos.md 安装依赖后重试。" >&2
        exit 1
    fi
done
if [[ ! -d .venv ]]; then
    python3.12 -m venv .venv
fi
if ! .venv/bin/python -c 'import sys; sys.exit(sys.version_info[:2] != (3,12) or sys.prefix == sys.base_prefix)'; then
    echo "当前 .venv 不是有效的 Python 3.12 虚拟环境，请先移走旧环境并重试。" >&2
    exit 1
fi
.venv/bin/python -IB desktop/mac/opencv.py
.venv/bin/python tools/configure.py
laplace_source="${MAAFGO_LAPLACE_SOURCE:-../fgomaa}"
if [[ -n "${MAAFGO_LAPLACE_SOURCE:-}" || ( "${1:-}" == --mxu && -f "$laplace_source/runtime/laplace/manifest.json" ) ]]; then
    .venv/bin/python -B tools/install_farm_laplace.py --mac-source "$laplace_source"
fi
if [[ "${1:-}" == --mxu ]]; then
    npm --prefix web/battle-editor ci --no-audit --no-fund
    npm --prefix web/battle-editor run build
    .venv/bin/python -B desktop/mac/build.py
    echo "已就绪。请先启动模拟器和 FGO，再打开同目录的 MaaFgo MXU.app。"
else
    export FLUTTER_SUPPRESS_ANALYTICS=true
    .venv/bin/python -B desktop/mac/build_console.py "$@"
    if [[ ! -e tools/laplace-kit ]]; then
        if ! .venv/bin/python -B tools/build_laplace_bridge.py --kit tools/laplace-kit "$@"; then
            echo "未能准备可选的 Laplace 编译工具，普通周回仍可使用。请按 docs/farm.md 检查 Flutter 依赖。" >&2
        fi
    fi
    echo "已就绪。双击 MaaFgo Console.app 打开控制台，或双击“打开编队编辑器.command”直达工坊。"
fi
