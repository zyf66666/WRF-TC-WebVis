# 参与维护

在独立环境安装 `python -m pip install -e ".[test]"`，提交前执行
`python -m pytest -q`、`node --test tests/test_ui_selection.cjs`（Node.js 22 或更新版本）和 `python scripts/smoke.py`。
新算法请先给出可计算的参考场、单位、坐标、适用条件和容差，添加会失败的用例，再改代码。
更新依赖和安装器后重新检查六种安装路径。

提交反馈时选择相符的模板。

- [科学数值或物理诊断](.github/ISSUE_TEMPLATE/science.md)记录变量、单位、取样范围和参考值。
- [安装、启动或网页操作](.github/ISSUE_TEMPLATE/installation-ui.md)记录运行环境、安装方式、操作步骤和最短报错。
- [功能反馈](.github/ISSUE_TEMPLATE/feature.md)描述使用场景、当前做法和可验证的期望结果。

请优先用内置合成样例复现。分享截图、清单片段或报错前，移除访问令牌、本机路径、身份信息和未获授权的数据。完整看板、原始文件和完整日志留在本机。参见[脱敏复现示例](docs/reporting.md)。

计算错误应记录受影响版本、变量、有效时段和重新计算方法。任何默认值、
算法、文件格式或物理定义的变化都应写入 CHANGELOG。版本切换前保留原始数据与看板。
公开发行前沿用 [验收清单](docs/validation.md)。
