# 预览版验证记录

[返回首页](README.md) · [历史样本与实机边界](docs/enhancement-status.md) · [审阅建议](UPSTREAM.md)

## 编队与识别回归

2026-12-28，在整合按需复核和代码清理后的公开版源码（`563939f1`）上，使用 Python 3.12 和 MaaFramework 5.16.1 完成 1,295 项离线测试，全部通过。

| 范围 | 通过数 |
| --- | ---: |
| 编队、战斗、羁绊、库存、助战及业务模块等 40 个测试文件 | 593 |
| `tests/unit`，含截图缓冲区复用与颜色通道回归 | 564 |
| 连续编队、羁绊换人、出击路由、波次与会话等 6 个组件测试文件 | 114 |
| Agent 注册、MXU 打包和战斗资源检查 | 24 |

这里核对的是程序行为。首页的[识别率与计时](docs/enhancement-status.md#历史样本回放)来自开发期保存的对照数据，未用本次代码重新采集。下面保留此前的完整测试记录，两轮结果有重叠。

## 初版预览验证环境

2026-12-28　Windows x64 · Python 3.12.14 · MaaFramework 5.16.1 · Node.js 22.24.0

验证对象为整合上游 `596fc900` 后的 Enhanced 源码，代码提交至 `33dd5d28`。本次使用临时数据、内存控制器和离线回放。没有登录游戏、操作真实设备、消耗 AP 或提交梦火。

## 结果

Python 套件按测试用例去重，**5,125 项中 5,113 项通过，12 项跳过**。其中有 3 项在整组运行时报错，随后在独立进程通过。前端另有 **598 项通过**。

| Python 范围 | 发现用例 | 通过（含补测） | 跳过 |
| --- | ---: | ---: | ---: |
| `tests/` | 3,827 | 3,815 | 12 |
| `tests/unit/` | 561 | 561 | 0 |
| 特殊技能选项 | 11 | 11 | 0 |
| 组件组 1 | 293 | 293 | 0 |
| 组件组 2 | 236 | 236 | 0 |
| 组件组 3 | 197 | 197 | 0 |

- **独立复测**　主测试组在虚拟环境中有两项 Windows 命名管道测试报错。使用进程实际运行的 Python 3.12 解释器复测，`PipeTests` 4 项均通过。临时 Git 仓库测试曾报告环境配置值缺失，在新进程中运行 `test_validation.py` 5 项均通过。以上结果未重复计数。
- **离线样本**　主测试组另补测 2 项讨伐战截图、2 项本机 Laplace 回放。组件组 2 和 3 补测编队、风暴罐、固定助战及强化本结算共 4 项。八项均通过。测试使用本地样本，源码包不包含原始私人截图、个人 BOX 或模拟器运行数据。没有这些输入时会显示更多跳过项。
- **仍跳过 12 项**　6 项需要 Windows 符号链接权限，1 项依赖经典 Python 启动器注册的 3.12，2 项缺日服历史截图，3 项需要可选的礼装模板生成工具。
- **执行环境**　受限环境无法访问用户级互斥锁、部分 Windows 接口与 Git Bash。涉及这些依赖的测试使用独立目录重新执行，组件组 1 的 293 项完整通过，组件组 3 的两项工程锁相关用例也在重跑中通过。未关闭产品中的锁或授权校验。

| 其他检查 | 结果 |
| --- | --- |
| 只用标准库导入和执行规则 | `test_module_*.py` 137 项通过，已计入 Python 表。地图示例 5 项可单独运行 |
| 编辑器 | 前端 598 项通过，TypeScript 与 Vite 构建成功。主包约 674 kB，触发 500 kB 分块提示 |
| 资源 | JSON Schema 与已跟踪导入检查通过。`@nekosu/maa-tools@1.1.3` 检查国服、日服两套资源通过 |
| 虚拟控制器集成 | 使用真实 MaaFramework，验证编辑器启动、复用、任务结束后保持服务及停止 |

## 复现方法

从仓库根目录运行。第一组不需要第三方包。

```powershell
python -B -S -m unittest discover -s tests -p "test_module_map.py" -v
python -B -S -m unittest discover -s tests -p "test_module_*.py"
```

在单独的 Python 3.12 环境安装[测试依赖](tests/requirements.txt)，并使用 Node.js 22。完整回归与上游[检查流程](.github/workflows/check.yml)使用相同的分组。

```powershell
python -m pip install -r tests/requirements.txt
python tools/run_tests.py --suite unit
1..3 | ForEach-Object { python tools/run_tests.py --suite component --component-shard $_ }
python tests/run_maa_battle_editor_integration.py
npm --prefix web/battle-editor ci
npm --prefix web/battle-editor test
npm --prefix web/battle-editor run build
```

下面的已跟踪导入检查需要 Git 工作树。资源工具首次运行可能下载框架依赖。

```powershell
python tools/validate_schema.py --schema-dir deps/tools --resource-dirs assets/resource --exclude-dirs assets/resource/announcement --interface-files assets/interface.json --task-dirs assets/tasks assets/options --require-tracked-imports
npm ci
npx --yes @nekosu/maa-tools@1.1.3 check
```

## 尚未验收

- 没有生成或签发完整 Windows MXU 和 Android APK 发布包。注册、打包清单和内存控制器测试不能证明设备操作时序。
- 关前换人有[早期版本的有限实机记录](docs/enhancement-status.md)。当前整合版的连续跨关换人、真实梦火消耗和后续恢复仍待实测。
- 外置导出器使用合成文件和模拟客户端验证。未操作真实账号登录。Laplace 只验证有限场景的回放与模拟启动。
- 尚未验证在线桌面配对和多实例长期运行。第三方衍生素材的发布前检查见[审阅说明](UPSTREAM.md)。
