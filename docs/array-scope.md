# 从导出数组复算图面范围

看图时，先确认要统计的是整份数组、图中方窗，还是距中心一定半径以内的圆盘。三种范围可能给出不同的最大值。下文只涉及水平地图、切向风收支和超梯度力地图。

## 从双网格示例开始

1. 载入两个内置示例，按 1 km、3 km 排列。选择水平图、10 m 风速、共同模拟时长 15 分钟和 6 km 范围。保持自动中心。
2. 运行并导出看板。解压后找到本图卡的 `manifest.json` 和 `values.npz` 所在目录。两幅图的模式时刻均应为 2024-08-01 00:15:00，`stamp` 为 900 秒。在每个来源的 `records[index].i` 中核对文件内记录号，从 0 起分别为 3 和 1。
3. 将下面的 Python 代码保存为 `read_map.py`，在装有 NumPy 的环境中运行 `python read_map.py "图卡目录"`。不要把包含多张图卡的看板根目录传给脚本。

```python
import json
import sys
from pathlib import Path

import numpy as np

folder = Path(sys.argv[1])
m = json.loads((folder / "manifest.json").read_text(encoding="utf-8"))
scope = m["scope"]
R = scope["half_width_km"]
assert R == m["actual"]
with np.load(folder / "values.npz", allow_pickle=False) as a:
    for key, info in scope["arrays"].items():
        field = a[key]
        x, y = a[info["x"]][None, :], a[info["y"]][:, None]
        finite = np.isfinite(field)
        square = (abs(x) <= R) & (abs(y) <= R)
        disk = x*x + y*y <= R*R
        print(key, m["unit"], "圆盘有效点", int((finite & disk).sum()))
        for name, mask in [("stored", finite), ("window", finite & square),
                           ("outside", finite & ~square)]:
            v = field[mask]
            peak = float(v.max()) if v.size else None
            assert v.size == info[name]["finite"]
            assert peak == info[name]["maximum"]
            print(name, v.size, peak)
```

应得到下表结果。两个方窗的最大值相同只适用于这组示例。

| 数组 | 原生格距 | 全场形状 | 方窗形状 | 方窗有效点 | 全场最大值 (m/s) | 方窗最大值 (m/s) |
|---|---|---|---|---:|---:|---:|
| field_0 | 1 km | 81 × 81 | 13 × 13 | 169 | 30.233 | 26.846 |
| field_1 | 3 km | 41 × 41 | 5 × 5 | 25 | 30.172 | 26.846 |

若直接用 `np.nanmax(a["field_0"])` 报告图面风速，会把方窗外约 30.233 m/s 的峰值算进去。若改选第 5 分钟，3 km 示例没有同步输出，不能生成这张共同空间图。

## 清单如何描述取数范围

地图保留原有 NPZ 键名、数组和坐标。新卡的 `scope.half_width_km` 使用确认后的实际半宽。两轴坐标为相对各自中心的网格距离，单位 km。投影网格使用标称 DX、DY，详见[投影约定](real-grid.md)。按格点中心取闭区间 [−R, R]，不按像素边缘或格点覆盖面积加权。

| 图类 | `scope.storage` | NPZ 的范围 | `color_scale_basis` |
|---|---|---|---|
| 10 m 风速、气压 | full_domain | 各自完整原生域 | window，同图各面板共用方窗色标 |
| 位温异常、环境风切变 | cropped | 目标域裁剪区，可带窗外格点。参考环带另见 `ring` 和 `environment` | window |
| 切向风收支、超梯度力 | diagnostic_halo | 含差分边缘的裁剪区，每侧按半宽向上取整后再留 3 格，遇原生边界截断 | stored，各分量按所存数组单独定标 |

表中色标依据适用于自动模式。手动模式下 `color_scale_basis` 为 `fixed`，详见[固定色标与越界值](color-scales.md)。

色标依据指确定色标所用的数据范围。对称色标还会取正负最大绝对值。动力图的色标可能受窗外值影响。图面统计只用 `window`。裁剪区实际覆盖多少格，可从对应的 x、y 坐标复核。

- `scope.arrays` 按 NPZ 二维数组名称索引。`x`、`y` 为对应一维坐标键，`plotted` 表示是否选入 PNG 面板，未选分量仍可能随图导出。
- `stored` 统计整份存储数组，`window` 统计方窗，`outside` 是存储范围内方窗以外的部分。前两者的 `shape` 按 [行数, 列数] 排列。
- `points` 包含缺测格点，`finite` 只计有限值。无有效样本时 `minimum`、`maximum` 均为 JSON 的 `null`。有效点数随变量掩膜而变，不能把网格面积、方窗点数或圆周样本数直接当作有效点数。
- 收支的环平均项映射回网格后，同一半径可重复出现。方窗内格点平均与逐环等权平均含义不同。详见[科学验证边界](science-validation.md)。
- 旧卡可能没有 `scope`，路径、曲线、剖面及自定义图也不使用本约定。旧地图可核对 `actual` 与 NPZ 坐标后手动套用方窗掩膜，水平图用 `x_0`、`y_0` 等，专项动力图用 `x`、`y`。缺少实际半宽或坐标时无法凭数组形状确定图面。
