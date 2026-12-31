# 安卓签名与升级

## Enhanced 主分支

登录 GitHub，进入 [Enhanced installers](https://github.com/Magikarp2333/MaaFgoEnhanced/actions/workflows/packages.yml)，选择 `main` 上 Android 签名任务成功的运行。在 **Artifacts** 下载 `MaaFGO-android-arm64-v8a-release`，解压后安装 `MaaFGO-android-arm64-v8a-release.apk`。这是 Enhanced 固定签名的 ARM64 非调试版。不要安装工作流中间产物。主分支构建不会创建 GitHub Release。

**后续更新请继续从同一工作流的 `main` 下载新版 APK。** PR 和其他分支的调试包、上游标签包与 Enhanced 主分支版签名不同，无法相互覆盖。首次从其他签名切换时，先备份并核对本地库存、队伍缓存和运行配置，再卸载旧版、安装新版并重新授权。卸载或清除数据会删除应用数据。

### 主分支签名配置

向 `Magikarp2333/MaaFgoEnhanced` 的 `main` 推送提交，或在该工作流手动选择 `main` 和 `android` 或 `all`，会触发独立签名任务。维护者需在仓库的 **Settings → Environments** 创建 `android-main-signing`，将允许部署的分支限制为 `main`，不允许标签部署。仅在此环境配置以下两个 Secrets。

| 环境 Secret | 用途 |
| --- | --- |
| `ANDROID_KEYSTORE_BASE64` | Enhanced 专用 PKCS12 密钥库的 Base64 内容，密钥别名固定为 `maafgo-enhanced` |
| `ANDROID_KEYSTORE_PASSWORD` | 该密钥库的密码 |

公开证书为 [enhanced-certificate.pem](enhanced-certificate.pem)。PR 和其他分支构建仍生成 debug APK，不使用该签名环境。不要将上游密钥放入该环境，也不要用调试包替代签名失败的主分支包。

### 核对下载的签名

在仓库根目录运行以下命令。第二条命令中的文件名指解压后的 APK。将第一条输出的 SHA-256 指纹与第二条的签名证书 SHA-256 摘要比较，忽略冒号和大小写。签名验证失败或指纹不同，请停止安装。

```sh
openssl x509 -in Android/signing/enhanced-certificate.pem -noout -fingerprint -sha256
apksigner verify --verbose --print-certs MaaFGO-android-arm64-v8a-release.apk
```

## 上游标签签名

上游所有 `v*` 标签（包括 beta）使用独立的 Release 签名和 [release-certificate.pem](release-certificate.pem)。该公开证书仅用于校验上游 APK，不能用于核对 Enhanced 主分支版。上游证书的 SHA-256 指纹如下。

```text
1822fd4a3d09ed5400d72b72c6b8857d2a4f60d5b9e17bd464f2b469def2c929
```

上游统一发布流程显式传递下列仓库级 Secrets。前两项名称与 Enhanced 的环境 Secrets 相同，分别属于两套不同的签名配置。

| 仓库 Secret | 用途 |
| --- | --- |
| `ANDROID_KEYSTORE_BASE64` | 上游 PKCS12 密钥库的 Base64 内容 |
| `ANDROID_KEYSTORE_PASSWORD` | 密钥库密码 |
| `ANDROID_KEY_ALIAS` | 上游签名密钥别名 |
| `ANDROID_KEY_PASSWORD` | 上游签名密钥密码 |

上游标签构建使用 Android SDK 的 `apksigner verify` 验证签名，并用 `aapt` 检查非调试标志、ABI 和版本。APK 版本必须与标签一致。任一校验失败均阻止上传。每个正式签名构建还会保存 `release-verification-<abi>.json` 验证报告。

## 密钥备份

两套签名只提交各自的公开证书。私钥、密码、密钥库、Base64 内容和备份均保存在 Git 仓库之外，限制访问权限。备份恢复时需核对文件哈希、重新打开密钥库，并确认导出的证书指纹与相应公开证书一致。不要为解决构建问题重新生成签名密钥。
