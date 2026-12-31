#!/bin/bash
set -euo pipefail
export PATH=/usr/bin:/bin:/usr/sbin:/sbin

fail() {
    printf '%s\n' "$1" >&2
    exit 1
}

folder="MaaFgo Enhanced"
source_dir="$(cd "$(dirname "$0")" && pwd -P)/$folder"
apps="${HOME:?}/Applications"
target="$apps/$folder"

[[ -x "$source_dir/python/python3" && -f "$source_dir/console/stdio_host.py" ]] ||
    fail "请在原始 DMG 中运行安装程序，确保应用和运行环境完整。"
[[ ! -L "$apps" ]] || fail "个人应用程序目录是符号链接，请手动复制到本机非同步目录。"
[[ ! -e "$target" && ! -L "$target" ]] ||
    fail "已保留现有的 $target。请先备份，再将新版手动复制到其他本机目录。"

verify_app() {
    /usr/bin/codesign --verify --deep --strict "$1/MaaFgo Console.app" ||
        fail "应用签名校验失败。请核对 DMG 校验值，并从原始磁盘映像复制到本机非同步目录。"
}

verify_app "$source_dir"
mkdir -p "$apps"
stage="$(mktemp -d "$apps/.maafgo.XXXXXXXX")"
trap 'rm -rf "$stage"' EXIT
echo "正在安装到 $target"
/usr/bin/ditto "$source_dir" "$stage/$folder"
verify_app "$stage/$folder"
# Move only a verified, complete folder. Never merge with a concurrent install.
mv -n "$stage/$folder" "$apps/"
[[ ! -d "$stage/$folder" ]] || fail "目标位置已被占用，未覆盖已有文件。"
printf '安装完成。请推出 DMG，再打开 %s/MaaFgo Console.app\n' "$target"
