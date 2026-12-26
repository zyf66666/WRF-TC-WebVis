# Quickstart: plot wind on two native grids

[简体中文](quickstart-zh.md)

Compare a synthetic cyclone at the same model time on 1 km and 3 km grids. WebVis generates the sample locally, so you can plot it offline. The interface is in Chinese. Each step gives the label to look for.

## Start WebVis

On the [release page](https://github.com/zyf66666/WRF-TC-WebVis/releases), choose the ZIP for your operating system and processor and its matching `.sha256` file. Follow the [installation guide](install.md) to verify the checksum. Unpack the entire archive and run the launcher from the extracted application directory.

| Platform | Terminal command |
| --- | --- |
| Apple silicon macOS or x86_64 Linux | `./start.sh` |
| x86_64 Windows PowerShell | `.\start.ps1` |

To run from source, install uv and work from the project root. On macOS or Linux run `./scripts/install-source.sh`, then `./scripts/start-source.sh`. In Windows PowerShell run `.\scripts\install-source.ps1`, then `.\scripts\start-source.ps1`. The first installation needs internet access to get dependencies.

Keep the terminal open. If the page does not open automatically, use the full address printed in the terminal in your local browser. Keep the `#` and the access token that follows it. Hide this address when sharing screenshots or errors.

## Plot 10 m wind speed at 15 minutes

1. Click **载入双分辨率示例** (load the two-grid example). In **试验数据** (experiment data), keep both the 1 km and 3 km experiments checked. On an empty board you can first click **试画第一张图** (make a first plot), then use the settings below to select the time and window.
2. Under **绘图类型** (plot type), choose **水平图** (horizontal map). Set **变量** (variable) to **10 m 风速** (10 m wind speed) and **时间轴** (time axis) to **自起报以来的模拟时长** (elapsed time since initialization).
3. Choose **T + 15 分钟** (15 minutes) under **共同输出时次** (common output time). Enter `6` in **分析半径 · km** so the analysis radius is 6 km. Keep automatic centering and click **运行出图** (generate plot).
4. Wait for the new plot card. It should show the native 1 km and 3 km grids, both at **2024-08-01 00:15:00**. The two panels on this card share a color scale.

![Illustrated steps to load the two-grid example and plot at 15 minutes with a 6 km radius. The lower panel contains the generated wind map.](images/quickstart.png)

## Compare two times

Open **绘图示例** (Examples) and search for `wind map`, or keep the settings from the last step. Choose **固定色标** (fixed scale), enter 0 and 40 m/s, and plot minute 15 and minute 0 separately. Click **与当前图并排** under the other thumbnail to see the two saved images together. **沿用色标** loads an existing card’s range for a new independent plot. See the [11 examples](../examples/README.md) and [color limits](color-scales.md).

## Save and check the result

On the card, click **PNG ↓** for the image, **参数 ↓** for the JSON parameters, or **数值 ↓** for the NPZ arrays. To save the whole board, click **导出看板 ↓** (export board). The card directory inside the ZIP contains `manifest.json` and `values.npz`.

- The manifest's `stamp` should be `900` seconds. The zero-based native record numbers are `3` and `1`. For each entry in `sources`, check the selected `records[index].i`.
- The plotted square extends 6 km in each direction from the center. Its maximum wind speed is about **26.846 m/s** on each grid. The NPZ also stores points outside that square. Follow [Recompute the plotted window](array-scope.md) to check the window and the full domain separately.
- To check time sampling, switch the plot type to **时间序列图** (time series) and run again. The 1 km run keeps 7 native records and the 3 km run keeps 3.

To use your own data, enter the absolute path for one file or experiment directory in **本机目录或 wrfout 路径** (local directory or wrfout path), then click **检查并添加** (check and add). Put one experiment's native WRF NetCDF outputs directly in each directory. A directory may contain nested domains. For a result you plan to reproduce for a paper, you can check **完整核验输入文件 · SHA-256** (full input verification) before the first plot. [Grid and time rules](guide.md) · [Redrawing and input verification](redraw.md)

## Troubleshooting

| What you see | What to check |
| --- | --- |
| The page is missing or an older page opened | Check that the server is running in the terminal, then use the full address from this run. WebVis chooses a free port if the requested one is occupied. Verify the version and build ID at the top of the page. |
| The source launcher reports a version or build mismatch | Run the source installer from your current checkout, then launch again. [Installation and upgrades](install.md) |
| **无共同输出时次** (no common output time) | Check that both runs are selected and review their date ranges and time axis. The example has common outputs at 0, 15, and 30 minutes. For experiments with different initialization times, decide whether to match model dates or elapsed time. |
| The requested area exceeds coverage | Check the distance from the center to the grid edge. Reduce the analysis radius or choose a different domain. If you accept a reduction, the manifest records the radius used. |
| A card is marked as damaged | Open other cards as usual. Review the cards to be omitted before confirming an export. [Board recovery](board.md) |

Distances in kilometers use nominal model grid spacing. Regular latitude–longitude grids fall outside current support. The tangential momentum budget, radial force balance, and comparisons of real projected grids at different spacings are research features. Press Ctrl+C in the terminal to stop. For help, reproduce the issue with this sample if possible and follow the [reporting and redaction guide](reporting.md). [Scientific validation and limits](science-validation.md)
