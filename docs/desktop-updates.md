# Mac 和 Windows 桌面版更新

## 首次安装或从旧版升级

如果「系统设置」里还没有「软件更新」，请先手动安装一次带更新功能的桌面版。等任务和队列全部结束，保存编辑内容，退出程序并备份下表中的数据。无需卸载旧版。

从 [GitHub Releases](https://github.com/Magikarp2333/MaaFgoEnhanced/releases) 下载对应的安装包和同名 `.sha256`、`.sig` 文件。Windows 也可以从 [Enhanced installers](https://github.com/Magikarp2333/MaaFgoEnhanced/actions/workflows/packages.yml) 下载本仓库 `main` 对应平台的 ZIP 并解压。**旧版客户端不会验证 `.sig`**，首次安装或从旧版升级时，建议先[离线验签](#离线验签)，通过后再安装。

本仓库 `main` 使用固定的自签名证书签署 macOS App、Flutter 框架和 DMG，并使用固定的 Authenticode 自签名证书签署 Windows 主程序和安装程序。macOS 版未经 Apple 公证。系统仍可能提示无法验证发布者，无需将自签名证书加入系统信任列表。

| 平台 | 安装方法 | 配置和数据位置 |
| --- | --- | --- |
| Apple Silicon Mac，macOS 15 及以上 | 打开 DMG，将 `MaaFgo Enhanced.app` 拖到「应用程序」，已有旧版时选「替换」。推出 DMG，再从「应用程序」启动。 | `~/Library/Application Support/MaaFgo Enhanced/`。可从应用菜单「在访达中打开用户数据文件夹」定位。 |
| Windows 10 及以上 x64 或 Windows 11 ARM64 | 运行对应架构的 `Setup.exe`，升级时选择原安装目录。 | 安装目录下的 `config`、`Instances`、`history`、`debug` 等目录。默认安装在 `%LOCALAPPDATA%\Programs\MaaFgoEnhanced\`。 |

Mac 更新只替换 App，Windows 更新只替换程序文件，保留配置、编队、BOX、历史和多实例数据。Mac 旧版若是整个文件夹，请先阅读[旧版文件夹迁移说明](macos.md#从旧版文件夹迁移)。

## 在控制台更新

1. 打开「系统设置 → 软件更新」。默认在启动时及运行期间每 12 小时检查一次。关闭自动检查后仍可手动检查。
2. 默认「稳定版」只接收正式发布。选择「预览版」也会收到预发布版本。只提示与本机平台和架构匹配的更高版本，切回稳定版不会降级。
3. 确认更新后，程序先核对 `.sha256` 文件，用内置的固定 Ed25519 公钥验证 `.sig`，再下载安装包并核对实际大小和 SHA-256。任何一步校验失败都会停止更新。通过后，程序会等到空闲时安装并重启。
4. 正在执行的任务、待执行队列、外部任务或尚未保存的编辑会让更新继续等待。请保存编辑内容并等任务自然结束。也可以取消等待，稍后再更新。

## 离线验签

桌面版使用独立的更新签名。每个 `.sig` 是 64 字节的二进制 Ed25519 签名，覆盖版本号、构建号、平台、架构、完整提交哈希、文件名、文件大小和 SHA-256。公钥见 [desktop/signing/update.pem](../desktop/signing/update.pem)。

使用可信的发布源码，准备 Python 3.11 或更高版本，提前运行 `python -m pip install cryptography`。将同一平台和架构的安装包、`.sha256`、`.sig` 保持原名放入同一个目录。以下示例在项目根目录验证构建号为 22 的 macOS 包，假设当前 `HEAD` 就是该构建的提交。

```sh
python -m desktop.sign_updates --verify --platform macos --arch arm64 \
  --commit "$(git rev-parse HEAD)" --build 22 --directory "/path/to/macos-arm64"
```

请按实际情况替换构建号和目录。`--commit` 需要完整的 40 位提交哈希。Windows 包使用 `--platform windows` 和 `--arch x64` 或 `--arch arm64`。验证通过后会显示 `Verified Ed25519 and SHA-256` 和文件名。若验签失败，请停止安装，核对文件来源和构建信息。

## 给发布者

[Enhanced installers](../.github/workflows/packages.yml) 在 GitHub 构建 Windows 和 Android。Mac 由维护者在本机使用 [打包Mac.command](../打包Mac.command) 生成，详见[本机打包说明](macos.md#本机编译签名-dmg)。两边都不会自动创建 GitHub Release。桌面版的前两段版本号来自 `console/pubspec.yaml`，末段使用同一提交对应的 Enhanced installers 构建号。重试同一次运行时构建号保持不变。

稳定版请手动创建指向构建提交的 `enhanced-X.Y.Z` 标签并发布正式 Release。`v*` 标签会触发[上游发布流程](../.github/workflows/install.yml)。只使用本仓库 `main` 的签名产物，其他分支的开发构建不提供更新签名。解压 Windows 的最终签名产物，和本机生成的 Mac 产物核对版本号及提交，按原名上传文件。例如版本 `0.1.42`、提交前八位为 `1234abcd` 时，安装包名如下。

- `MaaFgoEnhanced-0.1.42-1234abcd-macOS-arm64.dmg`
- `MaaFgoEnhanced-0.1.42-1234abcd-Windows-x64-Setup.exe`
- `MaaFgoEnhanced-0.1.42-1234abcd-Windows-arm64-Setup.exe`

每个安装包都要附上在完整文件名后追加 `.sha256` 和 `.sig` 的两个文件，例如 `MaaFgoEnhanced-0.1.42-1234abcd-macOS-arm64.dmg.sha256` 和 `MaaFgoEnhanced-0.1.42-1234abcd-macOS-arm64.dmg.sig`。三份附件都须有 GitHub 提供的 SHA-256 摘要。发布预览版时勾选 **Pre-release**。更新器只读取本仓库已公开的 Release，跳过草稿、旧命名和缺少校验信息或签名的安装包。
