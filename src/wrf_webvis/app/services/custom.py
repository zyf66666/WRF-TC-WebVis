"""Run trusted, user-authored plotting scripts in the current Python runtime.

The caller is responsible for exposing this feature only to users who are
trusted to run Python code on the machine hosting WebVis.
"""

from __future__ import annotations

import json
import math
import os
from pathlib import Path
import shutil
import signal
import subprocess
import sys
import tempfile
import threading
import time

from PIL import Image, UnidentifiedImageError


WORKER = Path(__file__).with_name("custom_worker.py")
PROJECT_ROOT = Path(__file__).resolve().parents[4]
LOG_LIMIT = 64 * 1024
LOG_TRUNCATION_NOTICE = "\n[日志已截断]"

EXAMPLE = """from wrf_processing_v3.netcdf import open_dataset
import numpy as np
import matplotlib.pyplot as plt

if not FILES:
    raise ValueError("请在文件列表中添加至少一个 wrfout 文件")

# RECORDS is populated by WebVis. A direct call with only FILES keeps the old default.
selected = globals().get("RECORDS")
record = selected[0] if selected else dict(path=FILES[0], index=0, date="unknown")
index = record["index"]
stamp = record["date"]
print(f"{stamp} index={index}")
with open_dataset(record["path"]) as ds:
    if "U10" not in ds.variables or "V10" not in ds.variables:
        raise ValueError("所选 wrfout 缺少 U10 或 V10")
    u10 = np.ma.asarray(ds.variables["U10"][index, :, :], dtype=float)
    v10 = np.ma.asarray(ds.variables["V10"][index, :, :], dtype=float)
    speed = np.ma.sqrt(u10 * u10 + v10 * v10)

fig, ax = plt.subplots(figsize=(7, 5))
image = ax.pcolormesh(speed, shading="auto", cmap="viridis")
fig.colorbar(image, ax=ax, label="10 m wind speed (m s-1)")
ax.set(title=f"{stamp}  ·  index={index}", xlabel="west_east grid index", ylabel="south_north grid index")
fig.tight_layout()
plt.show()
"""


def check(code: str) -> None:
    """Compile script text without importing or executing it."""
    if not isinstance(code, str) or not code.strip():
        raise ValueError("绘图代码不能为空")
    try:
        compile(code, "<custom-plot>", "exec")
    except (SyntaxError, ValueError, TypeError) as exc:
        message = f"Python 语法检查失败：{exc}"
        raise ValueError(message) from exc


def _validated_files(files: list[str]) -> list[str]:
    if not isinstance(files, list):
        raise ValueError("FILES 必须是文件路径列表")
    result: list[str] = []
    for item in files:
        if not isinstance(item, str) or not item.strip():
            raise ValueError("文件列表中包含无效路径")
        path = Path(item).expanduser()
        if not path.exists() or not path.is_file():
            raise ValueError(f"输入文件不存在或不是普通文件：{item}")
        result.append(str(path.resolve()))
    return result


def _stop_process(process: subprocess.Popen[bytes]) -> None:
    if process.poll() is not None:
        return
    if os.name == "nt":
        try:
            subprocess.run(
                ["taskkill", "/PID", str(process.pid), "/T", "/F"],
                stdout=subprocess.DEVNULL,
                stderr=subprocess.DEVNULL,
                timeout=5,
                check=False,
            )
        except (OSError, subprocess.SubprocessError):
            process.kill()
    else:
        try:
            os.killpg(process.pid, signal.SIGTERM)
        except ProcessLookupError:
            return
        try:
            process.wait(timeout=0.8)
        except subprocess.TimeoutExpired:
            try:
                os.killpg(process.pid, signal.SIGKILL)
            except ProcessLookupError:
                pass
    try:
        process.wait(timeout=2)
    except subprocess.TimeoutExpired:
        process.kill()
        process.wait()


def _read_log(stream, captured: bytearray, state: dict[str, bool]) -> None:
    while True:
        chunk = stream.read(4096)
        if not chunk:
            return
        remaining = LOG_LIMIT - len(captured)
        if remaining > 0:
            captured.extend(chunk[:remaining])
        if len(chunk) > max(remaining, 0):
            state["truncated"] = True


def _log_text(captured: bytearray, truncated: bool) -> str:
    result = captured.decode("utf-8", errors="replace")
    return result + (LOG_TRUNCATION_NOTICE if truncated else "")


def _validate_png(path: Path) -> None:
    try:
        with Image.open(path) as image:
            if image.format != "PNG":
                raise ValueError("输出文件不是 PNG")
            image.verify()
        with Image.open(path) as image:
            image.load()
    except (OSError, UnidentifiedImageError, Image.DecompressionBombError) as exc:
        raise ValueError("OUTPUT_PATH 必须包含一张有效的 PNG 图片") from exc


def _mpl_config_dir() -> Path:
    configured = os.environ.get("MPLCONFIGDIR", "").strip()
    if configured:
        path = Path(configured).expanduser()
    elif sys.platform == "darwin":
        path = Path.home() / "Library" / "Caches" / "WRF-TC-WebVis" / "matplotlib"
    elif os.name == "nt":
        path = (
            Path(os.environ.get("LOCALAPPDATA", Path.home() / "AppData" / "Local"))
            / "WRF-TC-WebVis"
            / "matplotlib"
        )
    else:
        path = (
            Path(os.environ.get("XDG_CACHE_HOME", Path.home() / ".cache"))
            / "WRF-TC-WebVis"
            / "matplotlib"
        )
    path.mkdir(parents=True, exist_ok=True)
    return path.resolve()


def run(
    code: str,
    output: Path,
    files: list[str],
    dpi: int = 130,
    timeout: float = 600,
    cancel: threading.Event | None = None,
    *,
    records: list[dict] | None = None,
) -> str:
    """Execute trusted plotting code and atomically publish one valid PNG."""
    check(code)
    checked_files = _validated_files(files)
    if isinstance(dpi, bool) or not isinstance(dpi, int) or dpi < 1 or dpi > 1200:
        raise ValueError("DPI 必须是 1 到 1200 之间的整数")
    if (
        isinstance(timeout, bool)
        or not isinstance(timeout, (int, float))
        or not math.isfinite(timeout)
        or timeout <= 0
    ):
        raise ValueError("运行时限必须是有限正数")
    if cancel is not None and not isinstance(cancel, threading.Event):
        raise ValueError("cancel 必须是 threading.Event 或 None")

    target = Path(output).expanduser().resolve()
    if target.exists() and target.is_dir():
        raise ValueError("输出路径必须是 PNG 文件路径")
    target.parent.mkdir(parents=True, exist_ok=True)
    mpl_config_dir = _mpl_config_dir()
    started = time.monotonic()
    process: subprocess.Popen[bytes] | None = None

    with tempfile.TemporaryDirectory(prefix="wrf-webvis-custom-") as temporary:
        work = Path(temporary)
        source = work / "custom_code.py"
        generated = work / "output.png"
        source.write_text(code, encoding="utf-8")
        # Pass large inventories via a private temporary file, including on Windows.
        inventory = work / "inputs.json"
        inventory.write_text(json.dumps(dict(files=checked_files, records=records or [])),
                             encoding="utf8")
        command = [
            sys.executable,
            str(WORKER),
            str(source),
            str(generated),
            str(dpi),
            str(inventory),
        ]
        environment = os.environ.copy()
        environment["MPLBACKEND"] = "Agg"
        environment["MPLCONFIGDIR"] = str(mpl_config_dir)
        flags = subprocess.CREATE_NEW_PROCESS_GROUP if os.name == "nt" else 0
        process = subprocess.Popen(
            command,
            cwd=PROJECT_ROOT,
            env=environment,
            stdin=subprocess.DEVNULL,
            stdout=subprocess.PIPE,
            stderr=subprocess.STDOUT,
            start_new_session=(os.name != "nt"),
            creationflags=flags,
        )
        captured = bytearray()
        log_state = {"truncated": False}
        assert process.stdout is not None
        reader = threading.Thread(
            target=_read_log, args=(process.stdout, captured, log_state), daemon=True
        )
        reader.start()

        try:
            while process.poll() is None:
                if cancel is not None and cancel.is_set():
                    raise RuntimeError("自定义绘图已取消")
                if time.monotonic() - started >= timeout:
                    raise RuntimeError(f"自定义绘图超时（{timeout:g} 秒）")
                time.sleep(0.05)
            reader.join(timeout=2)
            log = _log_text(captured, log_state["truncated"])
            if process.returncode != 0:
                raise RuntimeError(
                    f"自定义绘图执行失败（退出码 {process.returncode}）\n{log[-16000:]}"
                )
            if cancel is not None and cancel.is_set():
                raise RuntimeError("自定义绘图已取消")
            if not generated.is_file():
                raise RuntimeError(
                    "脚本未生成图片：请创建一张 Matplotlib 图，或将 PNG 保存到 OUTPUT_PATH"
                )
            try:
                _validate_png(generated)
            except ValueError as exc:
                raise RuntimeError(str(exc)) from exc

            staged: Path | None = None
            try:
                with tempfile.NamedTemporaryFile(
                    prefix=f".{target.name}.", suffix=".tmp", dir=target.parent, delete=False
                ) as stream:
                    staged = Path(stream.name)
                shutil.copyfile(generated, staged)
                _validate_png(staged)
                if cancel is not None and cancel.is_set():
                    raise RuntimeError("自定义绘图已取消")
                os.replace(staged, target)
                staged = None
            finally:
                if staged is not None:
                    staged.unlink(missing_ok=True)
            return log
        except BaseException:
            if process.poll() is None:
                _stop_process(process)
            raise
        finally:
            process.stdout.close()
            reader.join(timeout=2)
