#!/bin/sh
set -eu
CDPATH='' cd -- "$(dirname "$0")"
app="$PWD/MaaFgo Console.app"
if [ ! -x "$app/Contents/MacOS/MaaFgoConsole" ] || [ ! -x .venv/bin/python3 ]; then
    echo "请先运行 ./安装Mac环境.command 构建增强控制台，并将应用留在项目目录中。" >&2
    exit 1
fi

if [ "$#" -eq 0 ]; then
    exec /usr/bin/open "$app"
fi
# Launch Services passes arguments only to a new process.
exec /usr/bin/open -n "$app" --args "$@"
