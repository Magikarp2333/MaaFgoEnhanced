# 在 Mac 上使用 Flutter 控制台、ADB 和 Laplace

[项目首页](../README.md) · [控制台操作](../console/README.md) · [个人 BOX](data-import.md) · [自动配队](farm.md) · [项目 MCP](agent-mcp.md)

## 安装与打开

**下载安装包**　Apple Silicon 和 macOS 15 及以上可从 [GitHub Releases](https://github.com/Magikarp2333/MaaFgoEnhanced/releases/latest) 下载 `*-macOS-arm64.dmg`。DMG 由维护者在本机编译和签名。请一并下载同名的 `.sha256` 和 `.sig`，按[离线验签说明](desktop-updates.md#离线验签)核对后再打开。

1. 将左侧的 **MaaFgo Enhanced** 拖到右侧「应用程序」文件夹，等复制完成后推出 DMG。
2. 从「应用程序」打开 **MaaFgo Enhanced**。App 已内置 Flutter、Python、MaaFramework、后台和资源。连接模拟器还需要 ADB。主分支使用固定的自签名证书签署 App、Flutter 框架和 DMG，未经 Apple 公证，首次打开可能出现系统提示。无需将证书设为「始终信任」。
3. 更新时先结束任务并退出 App，再拖入新版，选择「替换」。配置、编队、BOX、截图、历史和多实例数据保存在 `~/Library/Application Support/MaaFgo Enhanced/`，替换 App 时会保留。可用菜单「MaaFgo Enhanced → 在访达中打开用户数据文件夹」定位，退出 App 后备份整个目录。

### 从旧版文件夹迁移

先退出旧版并备份。首次启动且上面的数据目录尚不存在时，新版会从旧版安装器的默认目录 `~/Applications/MaaFgo Enhanced/` 复制本地数据，保留旧目录。已有新版数据时直接使用，不会重新导入或合并。请核对连接、编队、账号和历史后再决定是否清理备份。

旧版若安装在自选目录，可在**首次打开新版前**把完整旧目录复制到上述旧版默认位置，避免覆盖同名目录。若 `config/gui-instances.json` 记录了原安装位置的绝对路径，请在副本中将主目录改为 `..`，子实例改为 `../Instances/实例名`。外部独立工程请先将相应实例复制到旧目录的 `Instances/` 下并调整路径。发现外部实例、数据链接等异常时会停止迁移，保留原件。可选的 Laplace 引擎需重新安装。

### 本机编译签名 DMG

维护者在 Apple Silicon Mac 上准备下文的源码环境、GitHub CLI 和本机签名备份。首次运行前在项目根目录执行 `.venv/bin/python -m pip install ds-store==1.3.4 cryptography==51.0.1`。打包脚本从登录钥匙串读取密码，原生签名与更新签名分别使用本机加密的 `macos.p12` 和 `update.pem`，不需要导出私钥或在终端输入密码。

发版时先推送 `main`，再在本机双击 [打包Mac.command](../打包Mac.command)，或在项目根目录执行 `./打包Mac.command`。默认用 `gh` 按完整提交号查询本次推送的 Enhanced installers 构建号。手动运行 Windows 构建或无法查询时，可用 `./打包Mac.command --build 42`，将 42 替换为同一提交的实际构建号。需要沿用 Flutter 缓存时追加 `--offline`，Python 依赖和 Laplace 自检仍可能联网。

脚本仅打包干净的本机 `main`，在临时副本中编译 Flutter、Swift 与 Laplace 工具，签署 App、框架和磁盘映像，并从 DMG 复制安装副本进行验签、启动和更新器检查。成功后在仓库同级的 `安装包/<提交前八位>/` 生成 DMG、`.sha256` 和 `.sig`。再次运行会复核已有产物。如需重新打包，请用 `--output` 指定新目录。脚本不会安装、上传或发布。发布前请按[桌面版发布说明](desktop-updates.md#给发布者)核对版本。

### 从源码安装

Mac 与 Windows 共用 Flutter 界面、编队工坊、任务资源和 Python Agent。已构建好时，直接双击项目根目录的 **`MaaFgo Console.app`** 或 **`打开增强控制台.command`**。只编辑方案或试算时无需启动模拟器，双击 **`打开编队编辑器.command`** 即可直达工坊，等同于 `./打开增强控制台.command --workshop`。

从源码构建需要 Apple Silicon、macOS 13 或更高版本、Xcode Command Line Tools（含 Git）、Python 3.12、ADB 和带 macOS 引擎的 Flutter SDK。本机使用 Flutter 3.50.3 ARM64。已有工具可跳过相应安装步骤。

1. 用 `xcode-select --install` 安装命令行工具。使用 Homebrew 时，执行 `brew install python@3.12` 和 `brew install --cask android-platform-tools`。
2. 准备 Flutter SDK。[构建脚本](../desktop/mac/build_console.py)依次查找 `FLUTTER_ROOT`、`PATH` 中的 `flutter` 和相邻的 `../.chaldea-tools/flutter`。若 Finder 找不到 SDK，在项目根目录运行 `FLUTTER_ROOT="/实际路径/flutter" ./安装Mac环境.command`。
3. 默认双击 **`安装Mac环境.command`** 即可创建 `.venv` 并构建控制台。首次安装需要网络。已有 Dart 包缓存时可运行 `./安装Mac环境.command --offline`，仅 Dart 依赖解析离线，Python 安装仍可能联网。

首次从源码安装时，脚本会从 PyPI 校验并编译 Mac 专用的 OpenCV，之后复用 `build/mac/opencv/` 中的缓存。控制台使用 ADB 截图，Python 端只构建图像处理和二维码识别所需的模块，避免与 MaaFramework 重复注册摄像头类 `CaptureDelegate`。已有源码环境请重新运行安装脚本。若只更新 Python 依赖，可在项目根目录执行 `.venv/bin/python -IB desktop/mac/opencv.py`。DMG 已包含编译好的版本。

**请将应用留在项目根目录。** 本地构建使用临时签名，未公证。应用需要同目录的 `.venv`、`console/`、`agent/`、`assets/` 和 `config/`。可把应用拖到 Dock 作为快捷方式。

## 连接模拟器

1. 启动模拟器和 FGO，保持横屏 16:9，推荐 1280 × 720。使用 Avo 独立虚拟机时，保持启动器和 scrcpy 窗口打开。ADB 操作默认屏幕 0，原版 Avo 的 5555 端口可能将游戏放在动态副屏。
2. 点侧栏「ADB 连接设置 → 查找模拟器」，从在线列表选择目标。多实例时在「系统设置 → 实例与连接设置」编辑对应实例。核对区服、地址和模拟器名称，推荐截图通道 `RawWithGzip`、输入方式 `AdbShell`。点「应用到列表 → 预检配置 → 确认保存并重连」。保存会清空尚未提交的任务参数。
3. 在「战斗监控 → 单帧识别」确认采集，核对观察时间和帧龄。这一步只读取当前画面，不点击游戏或保存截图。非战斗画面可能显示「未识别」。
4. 如需查看画面，在「任务中心 → 任务编排」只添加「截图」，点「预检组合」，核对设备后确认执行。查看 `debug/screencap/` 下最新 PNG，确认画面和账号后再添加其他任务。扫描、组队和战斗都会操作游戏。

**MultiProid** 启动后点「刷新设备」，按名称选择。实测两台国服模拟器分别为 `MP-FGO-1` 和 `MP-FGO-2`，分辨率均为 1920 × 1080。控制台会保留 ADB 返回的 `emulator-数字` 序列号，不需要把编号改成 TCP 端口。自动重连只认已保存的目标。若模拟器换了地址，请重新选择。详见[查找与重连模拟器](../console/README.md#查找与重连模拟器)。

**Avo** 首次构建且没有 `config/gui-instances.json` 时，安装器查找以下启动器，优先绑定 VM 2。重新构建会保留已有设置。

| 本机启动器 | 国服 ADB 地址 |
| --- | --- |
| `../Avo-FGO/VM/Avo VM 2.command` | `127.0.0.1:5565` |
| `../Avo-FGO/VM/Avo VM 3.command` | `127.0.0.1:5575` |

**一台设备对应一个数据目录。** 两台同时运行时可[共用主工程的 Agent 和资源](agent-mcp.md#多实例调度)，分别在 `Instances/MP-FGO-1/` 和 `Instances/MP-FGO-2/` 保存配置与 BOX。切换到 VM 3 时修改对应实例的设备地址。避免多个控制器同时操作同一设备。换账号后先核验好友 ID。

其他模拟器可用 `adb connect 127.0.0.1:端口` 连接，替换为实际端口。诊断 VM 2 时可先退出控制台，在项目根目录执行以下只读检查，核对设备、前台包名、屏幕和取图尺寸。

```sh
adb devices -l
.venv/bin/python -B tools/mac_adb.py --device 5565 --layer cn
```

## 接入本机 Laplace

打开「系统设置 → 通用设置 → Chaldea 与 Laplace」，点「下载源码并编译」。已有 ZIP 时点「编译并加载」。DMG 版内置工具，无需安装 Flutter 或其他客户端。程序在用户数据目录的 `config/Farm/` 下保存源码和编译结果。[查看步骤与校验方式](farm.md#下载源码或安装普通引擎)。

要跟进官方正式版，可在同一窗口开启「自动更新 Chaldea 源码」或点「立即更新源码」。已适配的版本自检通过后启用。若只需要新增的活动本，直接在「普通周回 → 当前关卡」更新关卡目录即可。

已有兼容的本机 fgomaa 目录时，可选择离线安装。DMG 版首次启动后退出 App，在终端运行以下命令，将最后的路径换成本机 fgomaa 目录。

```sh
runtime="/Applications/MaaFgo Enhanced.app/Contents/Resources/MaaFgo"
"$runtime/python/python3" -B "$runtime/tools/install_farm_laplace.py" --mac-source "/实际路径/fgomaa"
```

源码版安装器会用本机 Flutter SDK 准备编译工具。需要导入旧版兼容引擎时可用环境变量 `MAAFGO_LAPLACE_SOURCE` 指定来源。仅旧版 MXU 安装模式会自动查找相邻的 `../fgomaa`。只导入匹配版本的引擎、源码、许可和公开资料，不导入原账号。组件校验后放在 `config/Farm/`，源目录移动后仍能运行。单独安装并检查示例关卡可运行以下命令。

```sh
.venv/bin/python -B tools/install_farm_laplace.py --mac-source ../fgomaa
.venv/bin/python -B tools/farm.py 93000002 3 --inspect --offline
```

在「编队工坊 → 组队助手 → BOX 管理」按[导入说明](data-import.md)准备自己的 BOX，再进入「自动配队」试算并查看逐波结果。试算不会操作游戏。默认勾选「仅用本地资料」，缺少关卡等资料时可取消勾选，按需查询 Atlas 公开数据。Mac 和 Windows 共用 Laplace 协议 4 和模拟内核，详见[版本与验证方式](farm.md#在-mac-上接入本机-laplace)。

## 选装旧版 MXU 和网页工坊

另需 Node.js、npm 和 Rust。可执行 `brew install node rust`，然后在项目根目录运行 `./安装Mac环境.command --mxu`。此参数只构建 MXU 和网页工坊。如需两套界面，再运行一次无参数安装。

- **MXU**　双击 `MaaFgo MXU.app`，在左侧选择实例，在「连接设置」核对 ADB 地址和区服。首次配置只启用「截图」，点「开始任务」后可查看文件或「实时截图」。MXU 的 Avo 标签共用本地数据，单独保存在 `config/mxu-MaaFgo.json`。
- **网页工坊**　执行 `./打开编队编辑器.command --region CN` 打开国服页面，默认地址为 `http://127.0.0.1:18765/`。用 `./打开编队编辑器.command --stop` 退出服务。双击编辑器脚本优先启动 Flutter，只有单独安装 MXU 时才默认打开网页工坊。
- **平台差异**　[MXU 构建脚本](../desktop/mac/build.py)固定 [MXU v1.13.10](https://github.com/xlxyvergil/MXU-scan_select-/tree/v1.13.10)，保留 React 界面。[Mac 补丁](../desktop/mac/mxu.patch)适配 ADB、配置和工坊链接。BBchannel 和命名管道桌面配对仍需 Windows，Mac 可使用[项目 MCP 的 ADB 入口](agent-mcp.md)。

## 更新与排障

- 更新 Flutter 代码后重新运行安装脚本。只改 Swift 时可运行 `.venv/bin/python -B desktop/mac/build_console.py --reuse-frameworks`。修改 MXU 主配置后运行 `.venv/bin/python -B desktop/mac/build.py --reuse-binary`。修改网页前端后运行 `npm --prefix web/battle-editor run build`。
- 可检查「运行记录」、`debug/maafw.log`、`debug/mxu-tauri.log` 和 `config/BattleEditor/service.log`。请勿公开账号文件、原始日志和截图。
- 本机已验证 Flutter 控制台和 MXU 通过 ADB 采集 VM 2 国服画面、工坊启动和文件选择，以及 Laplace 模拟 BOX 离线回放。VM 3、日服及 Mac 上的真实编队和战斗仍待核验。

本地回归使用临时目录和模拟 BOX，无需连接游戏。最后一项需已安装 Laplace。

```sh
export TMPDIR=/private/tmp
.venv/bin/python -B -m unittest discover -s tests -p 'test_mac_*.py'
.venv/bin/python -B -m unittest discover -s tests -p 'test_mxu_packaging.py'
MAAFGO_TEST_LAPLACE=1 .venv/bin/python -B -m unittest discover -s tests -p 'test_farm_*.py'
```
