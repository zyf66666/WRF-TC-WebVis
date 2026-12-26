# 绘图示例 · Plot examples

在本机网页顶部点击 **绘图示例**。可以按中文、英文或下表的代码名搜索，空格分开的关键词需同时匹配。点击结果后合成数据和绘图参数才会载入。已有试验时，程序先询问是否替换选择，保留看板。核对参数后点击 **运行出图**。

Open **绘图示例** (Examples), search the English name or code below, and choose a preset. Click **运行出图** (Plot) to run it. [English walkthrough](../docs/quickstart-en.md) · [中文入门](../docs/quickstart-zh.md)

| 搜索词 | 图类 / Plot | 示例设置 |
| --- | --- | --- |
| `horizontal` | 水平图 / Horizontal map | 10 m 风速，15 min，±6 km，双网格 |
| `track` | 路径图 / Storm track | 自动中心，双网格各自保留 7 与 3 个时次 |
| `time_series` | 时间序列图 / Intensity time series | 中心气压，原始采样 |
| `time_radius` | 时间–半径 / Time–radius | 切向风，k=0 |
| `radius_height` | 半径–高度 / Radius–height | 水平风速，15 min |
| `time_height` | 时间–高度 / Time–height | 垂直速度 |
| `time_azimuth` | 时间–方位 / Time–azimuth | 水平风速，k=0 |
| `height_azimuth` | 高度–方位 / Height–azimuth | 切向风，15 min |
| `budget` | 切向风收支 / Tangential wind budget | 15 min，k=0，研究性用途 |
| `agradient` | 超梯度力 / Agradient force | 15 min，k=0，研究性用途 |
| `custom_code` | 自定义代码 / Custom Python | 首条所选记录，先审核代码，再确认运行 |

剖面和动力示例使用第一组 1 km 网格及 24 km 分析半径。k 是从 0 起算的原生层号。自定义代码以本机账户权限执行，仅运行可信脚本。合成数据用于检查操作、采样和计算流程。真实模拟的适用性见[科学验证说明](../docs/science-validation.md)。

## 合成涡旋的可复现实验

在网页选择“试画第一张图”。数据由 `wrf_processing_v3.sample.demo` 在工作目录
生成，网格为 81×81 与 41×41，间距分别为 1 km 和 3 km，5 个质量层，
包含模拟时长 0 到 30 分钟。首个格点 U10=3、V10=4 m/s，风速应为 5 m/s。
1 km 域中心初始为 (x,y)=(37,40)，每 5 分钟东移一个格点。两组物理轨迹相同。
比较图选 0、15、30 分钟，时间序列分别保留 7 和 3 个点。

安装后也可以运行下列命令。

```sh
python -c "from wrf_processing_v3.data import demo; print(demo('demo-output'))"
python scripts/smoke.py
```

自定义代码示例从第一条所选记录读取风速。所有代码只在手动运行时执行。
合成场仅用于检查数值和操作流程，风、温、压并非平衡模拟解。
模式顶没有覆盖 200 hPa，无法用作深层风切变算例。
