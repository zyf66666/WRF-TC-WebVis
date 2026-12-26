# WRF-TC-WebVis

**WRF-TC-WebVis 是一款在本地运行的可视化绘图工具，帮助你用 WRF 模拟数据快速绘制热带气旋分析所需的图。**

打开网页，选择 wrfout 文件、变量和时次，就能绘制台风路径、强度变化、风场分布、结构剖面和动力诊断图，无需编写绘图脚本。你还可以并排比较不同分辨率的试验，按各自的原始输出时次查看变化，保存图片、参数和数值，或运行自己的 Python 绘图代码。

**[下载 0.1.0b1 Beta 预发布版](https://github.com/zyf66666/WRF-TC-WebVis/releases/tag/v0.1.0b1)**　[本版验证与升级说明](docs/validation.md) · [四个真实风暴的验证范围](docs/beta-cases/README.md) · [嵌套与移动网格](docs/beta-grids.md) · [动力分量复核](docs/beta-dynamics.md) · [摩羯个例与前版全量验收](docs/yagi-2024/README.md)

[中文图解入门](docs/quickstart-zh.md) · [English quickstart](docs/quickstart-en.md) · [11 类绘图示例](examples/README.md) · [跨图固定色标](docs/color-scales.md) · [报告问题](docs/reporting.md)

![同一时次的 1 km 与 3 km 合成风场](docs/comparison.png)

## 快速开始

### 用独立包启动

从[发布页](https://github.com/zyf66666/WRF-TC-WebVis/releases/tag/v0.1.0b1)下载与系统和处理器匹配的 ZIP 及同名 `.sha256`。[核对摘要](docs/install.md)后完整解压，进入含启动脚本的目录。独立包已包含 Python 和运行依赖。

| 平台 | 下载包名称后缀 | 启动 |
| --- | --- | --- |
| macOS，Apple 芯片 | `macos-arm64.zip` | `./start.sh` |
| Linux，x86_64 | `linux-x86_64.zip` | `./start.sh` |
| Windows，x86_64 | `windows-x86_64.zip` | PowerShell 中运行 `.\start.ps1` |

首次启动请保留终端窗口，等待本机地址出现。macOS 包未经过 Apple 公证。如果系统策略阻止运行，可采用下方的源码安装方式。

### 从源码启动

安装 [uv](https://docs.astral.sh/uv/getting-started/installation/) 后，在项目根目录运行以下命令。首次准备环境需要联网，内置示例可以离线运行。

| 系统 | 源码安装与启动 |
| --- | --- |
| macOS、Linux | `./scripts/start-source.sh` |
| Windows PowerShell | `.\scripts\start-source.ps1` |

从旧版源码升级时，更新代码后先运行一次 `./scripts/install-source.sh`（Windows 用 `.\scripts\install-source.ps1`），再启动新版。

当前源码入口使用独立 Python 环境。手动安装还可在已激活的空白 Python 3.11 虚拟环境内运行 `python -m pip install .` 和 `python -m wrf_webvis.app.main`。[安装文档](docs/install.md)也提供独立包的本地构建和检查方法。

macOS 也可在访达中双击 [launch-mac.command](scripts/launch-mac.command)。首次安装和启动时应保留终端窗口。

### 试画与对比

1. 打开本机网页，选择 **试画第一张图**。试验 A 为 1 km、每 5 分钟，试验 B 为 3 km、每 15 分钟。
2. 切到 **时间序列图**，检查 7 个和 3 个原生采样点。点击 **运行出图** 新增图卡。
3. 使用自己的数据时，逐个输入文件或目录。每个目录放一组试验，允许多个嵌套域。展开试验后可设置时段、点选中心或输入真实个例的经纬度。
4. 下载 PNG、参数和 NPZ 数值，或导出整个看板。重新启动可以编辑旧参数并生成新图。

用 `--home "输出目录"` 指定本机工作位置。默认保存在用户主目录下的 `WRF-TC-WebVis-data`。若端口占用，会改用空闲端口。在终端按 Ctrl+C 退出。本机链接中含访问令牌，请勿转发。导出包可能包含原始文件路径、自定义脚本和运行日志。

### 并排看两个时次

点击 **绘图示例**，搜索 `wind` 或“风速”，载入 **水平图**。勾选 **固定色标**，下限填 0、上限填 40 m/s，点击 **运行出图**。再将共同输出时次从第 15 分钟改为第 0 分钟，重新运行。点击第 15 分钟缩略图下的 **与当前图并排**，即可对照四个面板。两张图各自保存，网格与采样不变。

### 重画一张能复核的图

点击 **编辑重画**，程序会重新扫描输入文件。来源变化或旧图缺少证据时，确认后另存新图。用于论文的结果建议从首次出图起勾选 **完整核验输入文件 · SHA-256**。参阅[重画与来源核验](docs/redraw.md)和[损坏图卡的恢复与导出](docs/board.md)。

想从导出数值检查图上看到的最大风速，可按[图面范围复算示例](docs/array-scope.md)操作。示例中两套网格在第 15 分钟、±6 km 方窗内的最大风速均为 26.846 m/s，整份数值文件还含窗外格点。

## 如何理解结果

- **基础图**　水平图、路径、时间序列。并排图保留各自原网格，使用共同物理范围、单位及色标。实际日期按文件时钟，模拟时长默认从 START_DATE 起算。
- **结构图**　时间–半径、半径–高度、时间–高度、时间–方位、高度–方位。适用变量与角度方向见[剖面方法](docs/sections.md)。
- **专项诊断**　[切向风收支、超梯度力](docs/physics.md)和[环境参考环带](docs/environment.md)。缺少边界层输入时不生成五项和或对应残差。切向风收支、超梯度力和真实个例不同格距的投影网格对比仅供[研究性分析](docs/science-validation.md)。
- **自定义代码**　[在网页运行可信的 Python 脚本](docs/custom.md)。示例按所选时段的第一条原生记录出图，自己的脚本可通过 `RECORDS` 逐条读取。脚本有本机用户权限，语法检查和重开看板均不会运行它。
- **样例**　[合成涡旋](examples/README.md)和[摩羯公开模拟按需下载](docs/yagi.md)。外部数据的许可独立于程序。
- **真实个例验收**　按[摩羯验证流程](docs/verify-yagi.md)检查原件、比较两种微物理方案，并核对[投影网格计算和独立参考](docs/real-grid.md)。
- **复现**　[数据定义与局限](docs/guide.md)、[与 wrf-python 的对照](docs/wrf-reference.md)、[验收与维护](docs/validation.md)。

目录中有大量文件时，可查阅[扫描、峰值内存与取消基准](docs/performance.md)。不同存储介质和主机负载会影响结果。

## 项目结构与协作

`src/wrf_processing_v3` 保存读取、跟踪和诊断，`src/wrf_webvis/app` 提供本机入口、绘图、任务、网页与存储。
`tests` 保存数值和接口用例，`scripts` 和 `packaging` 管理安装与自检。

自有代码使用 [MIT](LICENSE)，另见[第三方说明](THIRD_PARTY_NOTICES.md)。
欢迎提交可复现的问题和测试，详见[贡献说明](CONTRIBUTING.md)。引用时使用 [CITATION.cff](CITATION.cff) 并注明实际提交和数据版本。
