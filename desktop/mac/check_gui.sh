#!/bin/bash
# Launch the copied app from an unrelated directory with no user configuration.
set -euo pipefail
bundle="$(cd "$1" && pwd -P)"
root="$bundle/Contents/Resources/MaaFgo"
home="$(mktemp -d)"
cd "$home"
env -i HOME="$home" TMPDIR="$home" PATH=/usr/bin:/bin:/usr/sbin:/sbin \
    "$bundle/Contents/MacOS/MaaFgoConsole" &
app=$!
trap 'kill "$app" 2>/dev/null || true; wait "$app" || true' EXIT
for attempt in {1..60}; do
    kill -0 "$app"
    for child in $(pgrep -P "$app" || true); do
        command_line="$(ps -ww -p "$child" -o command= || true)"
        if [[ "$command_line" == *"$root/python/"*"$root/console/stdio_host.py"* ]]; then
            sleep 3
            kill -0 "$app" "$child"
            test -d "$home/Library/Application Support/MaaFgo Enhanced"
            echo "Flutter launched the installed Python host."
            exit 0
        fi
    done
    sleep 0.5
done
echo "Flutter did not start the installed Python host." >&2
exit 1
