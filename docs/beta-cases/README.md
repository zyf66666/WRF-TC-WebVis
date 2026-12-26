# 四个真实风暴的 WRF 模拟验收

这些记录用于复查读数、网格、图卡和数值实现。摩羯是西北太平洋台风，另三个个例是北大西洋飓风。所有风压数值均为模式输出或其派生量，未评估相对观测的预报技巧。原始数据须从各自来源取得。

## Michael · 2018 年 10 月 10 日

![Michael 16:15，3 km 与 1 km嵌套网格上的 10 米风速](michael.png)

上图使用同一次模拟的 Lambert 父域 d01（3 km，199 × 199）和子域 d02（1 km，399 × 399）。以各自的地面气压中心对齐，显示标称 ±75 km。两幅图共用色标，保留每个网格的原生采样。中心相隔约 1.41 km，不能仅凭中心接近就判定分辨率收敛。

- [地面场及路径报告](Michael-surface.json)覆盖 16:00、16:15 两时次。直接读取原生 U10、V10、PSFC、XLONG、XLAT。核对父子域属性、格距比 3、共同日期、时间序列及路径，16:15 图卡的两张全场风速数组与逐格重算值一致。d01 第二时次还分别以原生 Times 和只保留 XTIME 的版本复算，报告相同。
- [海平面气压图卡检查](Michael-SLP-nested.json)限 16:00。两域各保留原生 P、PB、PH、PHB、T、QVAPOR 的 79 个质量层及所需交错层。应用以推导的海平面气压定位。[分开的 wrf-python 1.4.2 对照](Michael-SLP.json)要求全场有限、每格绝对差 ≤ 0.0001 hPa、最低点索引一致。两域最大绝对差分别低于 8.53 × 10⁻⁷ 和 6.66 × 10⁻⁷ hPa。地面气压与海平面气压的中心和数值可以不同。
- 数据来自 [Fahrenheit Research（deepguess）提供的 WRF 250m Severe Weather 数据集](https://huggingface.co/datasets/deepguess/wrf-250m-severe-weather/tree/b715348082bcc0c2dc4fbfa1a4230bf71ec10159/michael)。这里取的是 d01 和 d02，未检验标题中的 250 m 格距。只读取了所需字节和字段，部分经镜像取得，未对整套归档做完整性认证。

复现时将上述版本的四份 `wrfout_d0{1,2}_2018-10-10_16_{00,15}_00` 放在单独目录。要复现地面气压定位，另存仅含 Times 及上述五个地面字段的副本，保留原始维度、单位与全局属性。读完整文件时程序会优先推导海平面气压。执行下面的命令时用环境变量指向对应目录。脚本输出 JSON，不写回原文件。可用 `--artifacts` 指向空目录保留本地图卡。图卡可能包含本地文件路径。

```sh
python scripts/check_nested_surface.py "$SURFACE" --domain d01 --domain d02 --date 2018-10-10T16:15:00 --radius 75
python scripts/check_nested_surface.py "$FULL" --domain d01 --domain d02 --start 2018-10-10T16:00:00 --end 2018-10-10T16:00:00 --radius 75
```

独立气压对照使用 `wrf.getvar(dataset, "slp", timeidx=0, units="hPa", meta=False)` 与 `wrf_processing_v3.sea_level.sea_level(dataset, 0)`。两者遵循同一气压订正约定。

## Harvey 和 Florence · 地面平均场

[Patel 等人的 WRF 输出](https://doi.org/10.5281/zenodo.5521632)中的 UCM d01 文件使用 9 km 标称格距。按文件内 XTIME 的分钟数和基准日期解码，原生时间间隔为 3 小时。选取的字段带有 `Time: mean` 属性。图上风速为平均风分量合成的模长。请勿与瞬时阵风、平均风速或观测最佳路径强度直接比较。

| 报告 | 源文件 | 文件内记录，从 0 起 | 模式日期和时刻 | 首猜 x, y |
| --- | --- | --- | --- | --- |
| [Harvey](harvey.json) | wrfout_harvey_ucm_d01.nc | 16–18 | 2017-08-26 00、03、06 时 | 55, 20 |
| [Florence](florence.json) | wrfout_florence_ucm_d01.nc | 10–12 | 2018-09-14 06、09、12 时 | 77, 35 |

每个个例按原生索引抽取 XLONG、XLAT、PSFC、U10、V10 和 XTIME。报告中的字段摘要对应各帧二维数组按行排列的小端 float32 字节。复查时可在原文件中选择表中时段，选地面气压，按近眼弱风区设置表中首猜，首次搜索半径 36 km，后续按程序规则扩大到 120 km。因地形影响，直接选全域最低 PSFC 会偏离目标。

每帧绘制 ±90 km 的气压与 10 m 风速，并导出三点路径、气压和全域最大风速序列。独立按局地最低 PSFC 核对中心，在完整原生数组上核对 Pa 转 hPa 和双精度风速模长，绝对容差分别为 10⁻⁹ hPa 和 10⁻⁹ m/s。六帧气压最大差小于 1.14 × 10⁻¹³ hPa，风速最大差为 0 m/s。该范围未覆盖完整生命周期、三维动力场或地形订正。

## 摩羯和专项诊断

见[三时次独立动力复核](../beta-dynamics.md)和[历史全量验收](../yagi-2024/README.md)。本版另以理想试验的原生边界层倾向核对五项收支。公开摩羯资料缺少这两个倾向，真实个例五项闭合仍待研究。参阅[嵌套网格验收](../beta-grids.md)和[科学边界](../science-validation.md)。

本目录中据上述公开模拟生成的结果、图和数据摘要按 [CC BY 4.0](https://creativecommons.org/licenses/by/4.0/) 分享。修改包括时次和字段筛选、单位换算、定位、绘图及误差统计。软件许可见仓库根目录。
