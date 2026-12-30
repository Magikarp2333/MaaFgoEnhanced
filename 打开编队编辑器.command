#!/bin/sh
set -eu
CDPATH='' cd -- "$(dirname "$0")"

# Explicit arguments control the legacy web editor. Keep MXU-only installs usable.
if [ "$#" -eq 0 ] && { [ -d "MaaFgo Console.app" ] || [ ! -x "MaaFgo MXU.app/Contents/MacOS/mxu" ]; }; then
    exec ./打开增强控制台.command --workshop
fi

# Keep service controls available during a front-end rebuild.
needs_page=yes
for arg in "$@"; do
    case "$arg" in
        --stop|--status|--help|-h) needs_page=no ;;
    esac
done

if [ ! -x .venv/bin/python ] || { [ "$needs_page" = yes ] && [ ! -f web/battle-editor/dist/index.html ]; }; then
    echo "网页编辑器缺少 Python 环境或前端页面，请先运行 ./安装Mac环境.command --mxu" >&2
    exit 1
fi

exec .venv/bin/python -B -X utf8 agent/battle_editor/launcher.py --no-takeover "$@"
