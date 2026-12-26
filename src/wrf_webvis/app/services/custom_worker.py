"""Child entry point for trusted custom plotting scripts."""

from __future__ import annotations

import json
from pathlib import Path
import runpy
import sys


def main() -> None:
    source = Path(sys.argv[1])
    output = Path(sys.argv[2])
    dpi = int(sys.argv[3])
    parameter = sys.argv[4]
    if parameter.lstrip().startswith("["):  # Pre-a3 scripts passed FILES as JSON.
        inputs = {"files": json.loads(parameter), "records": []}
    else:
        inputs = json.loads(Path(parameter).read_text(encoding="utf8"))

    import matplotlib

    matplotlib.use("Agg", force=True)
    import matplotlib.pyplot as plt

    plt.rcParams["savefig.dpi"] = dpi
    plt.show = lambda *args, **kwargs: None
    sys.path.insert(0, str(Path.cwd()))
    sys.path.insert(1, str(Path(__file__).resolve().parents[3]))
    sys.argv = [str(source)]
    runpy.run_path(
        str(source),
        run_name="__main__",
        init_globals={
            "OUTPUT_PATH": str(output), "DPI": dpi,
            "FILES": inputs["files"], "RECORDS": inputs["records"],
        },
    )

    if not output.exists():
        figures = plt.get_fignums()
        if not figures:
            raise RuntimeError(
                "没有生成图片：请创建一张 Matplotlib 图，或将 PNG 保存到 OUTPUT_PATH"
            )
        if len(figures) != 1:
            raise RuntimeError("生成了多张 Matplotlib 图：请把需要的图保存到 OUTPUT_PATH")
        plt.figure(figures[0]).savefig(output, format="png", dpi=dpi)
    plt.close("all")


if __name__ == "__main__":
    main()
