# 给 MaaFgo 维护者的审阅说明

[返回首页](README.md) · [变更记录](CHANGELOG.md) · [测试报告](TESTING.md)

感谢维护 MaaFgo。这份预览把功能放在一起，便于看清最终效果。希望先听听你对两个问题的意见。

1. 以地图导航为例，把可离线判断的规则提取到 `agent/modules`，保留原有动作名和回调入口，这种组织方式是否符合项目后续的维护习惯？
2. 如果只接收部分改动，你更希望优先看识别与结算修复，还是 BOX 和羁绊功能？MCP 队列、外置导出器和周回搜索可以分别讨论。

## 从一个小提交开始

首笔提交 `0d2d16ce` 相对[上游基线](https://github.com/xlxyvergil/MaaFgo/commit/596fc900ffd46eb8e7305d6cd9cb54a828655adb)只涉及 5 个文件。无需接入编辑器、BOX、MCP 或新的识别素材。

| 文件 | 这一步做了什么 |
| --- | --- |
| [agent/modules/__init__.py](agent/modules/__init__.py) 和 [navigation/__init__.py](agent/modules/navigation/__init__.py) | 提供无注册副作用的导入入口 |
| [map.py](agent/modules/navigation/map.py) | 提取重叠度、标签配对、模板分配、视角定位和重试计数 |
| [general_navigation_action.py](agent/custom/general_navigation_action.py) | 保留检测器、模板定位、截图、滑动、点击和停止处理 |
| [test_module_map.py](tests/test_module_map.py) | 用分数和坐标复现同分、空屏、原地等待及滑动停滞 |

在包含预览提交历史的仓库中，可以直接对比这一步。若使用源码压缩包，打开上表文件即可。

```powershell
git show --stat 0d2d16ce
git diff 596fc900 0d2d16ce -- agent/custom/general_navigation_action.py
python -B -S -m unittest discover -s tests -p "test_module_map.py" -v
```

重点可以看两处边界。模板同分时是否仍然按原来的行列顺序选取？本帧没有可用锚点时，能否避免用上帧的预测坐标点击？这次改造的目标是保留现有操作行为。实机滑动时序仍需另验。

## 再按依赖看完整改动

| 提交 | 审阅重点 |
| --- | --- |
| `0d2d16ce` | 地图导航示例，可独立试读和运行 5 项测试 |
| `21e40199` | [共用服务](agent/core)、[业务模块](agent/modules)与必要的数据模型，含导入和依赖环检查 |
| `80181a57` | [原生入口](agent/main.py)、[任务配置](assets/interface.json)、[识别和运行时](agent/battle)、设备互斥与回放 |
| `06d685bb` | [工坊服务](agent/battle_editor)、[项目 MCP](agent/project_mcp.py)、个人 BOX、候选搜索与打包 |
| `33dd5d28` | [前端源码](web/battle-editor/src)、界面测试及本地构建输出位置 |

这些提交按阅读顺序分组。后续提交有跨目录依赖，完整功能以分支末端为准。拆成独立 PR 时，建议把对应的注册、打包清单、测试和说明随功能一起提交。

- **识别与战斗**　先评估同名卡归属、宝具与礼装的独立开关，再看[出卡评分](agent/modules/battle/scoring.py)和[同场升级复核](tests/component/test_bond_upgrade_settlement.py)。识别结果回退与停止策略需要分别评审。
- **个人资料与换人**　先确定账号归属、旧库存接续和练度来源，再接入[关前换人](agent/custom/story_bond.py)。只读的[收益估算](agent/modules/bond/forecast.py)可单独讨论。
- **外部组件**　外置导出器、Laplace 与桌面控制有各自的安装和信任条件。地图示例及模块测试均不要求它们。

## 素材来源与维护说明

| 资料 | 此预览包含的内容 | 核对情况与维护建议 |
| --- | --- | --- |
| [国服卡面特征](docs/card-fusion.md#特征包来源与维护) | `card_fusion_cn.npz` 由本机 BBchannel、Mash 与项目素材生成，含局部模板、遮罩、颜色及头像特征 | 提交者已人工核对本次预览所含素材。若改为使用者本机生成，需同步调整[打包校验](tools/install-MXU.py)、默认值与测试 |
| [迪拜通知测试](tests/component/test_main_story_dubai_framework.py) | `cn_dubai_rois.npz` 保存 21 个图块，覆盖标题、提示、按钮、计数局部和定位区域 | 保持样本最小化。上游可自行决定是否收录或替换这些图块 |
| [BOX 索引与数字识别](docs/box-ocr.md#来源) | Atlas Academy 国服数据生成的版本索引，数字模板的许可说明随 [box_vision.py](agent/custom/box_vision.py) 保留 | 更新索引时注明来源与版本，重新检查国服开放进度推定 |
| [外置导出器](docs/data-import.md)与[周回模拟](docs/farm.md) | 包含适配代码与安装脚本。未附导出器 EXE、Laplace 运行时或账号快照 | 在线登录、第三方分发方式和真实 AP 执行需另行确认 |

沿用原仓库 [AGPL-3.0](LICENSE) 及原有署名。原项目的素材声明见[使用指南](README.md#免责声明)。
