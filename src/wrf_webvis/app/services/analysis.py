"""Coordinate one plot request. Store inputs and real sampling, never reuse stale computations."""

from datetime import datetime, timezone
from pathlib import Path
from uuid import uuid4
from tempfile import TemporaryDirectory
import json
import numpy as np
from wrf_processing_v3 import data
from ..storage.board import lock
from . import custom

KINDS = {
    "horizontal": 0,
    "radius_height": 1,
    "time_radius": 2,
    "time_azimuth": 3,
    "height_azimuth": 4,
    "time_series": 5,
    "track": 6,
    "time_height": 8,
    "custom_code": 9,
    "budget": 10,
    "agradient": 11,
}


def source(item, cancel=None):
    groups = data.scan(item["path"], item.get("origin") or None, item.get("spacing"))
    s = next((v for v in groups if v["domain"] == item["domain"]), None)
    if not s:
        raise ValueError("选择的域不存在")
    s["label"] = item.get("label") or s["label"]
    s["legend"] = item.get("label") or ""
    if item.get("start") or item.get("end"):
        s["records"] = [
            r
            for r in s["records"]
            if (not item.get("start") or r["date"] >= item["start"])
            and (not item.get("end") or r["date"] <= item["end"])
        ]
    if not s["records"]:
        raise ValueError("所选范围没有实际记录")
    s["track"] = data.track(
        s,
        item.get("seed"),
        item.get("corrections"),
        item.get("method", "min"),
        cancel,
        float(item.get("search_km", 20)),
    )
    s["gaps"] = data.gaps(s, item.get("cadence"))
    return s


def perform(root, req, cancel=None):
    from ..plotting.draw import draw

    root = Path(root)
    root.mkdir(parents=True, exist_ok=True)
    req = req.copy()
    kind = req.get("kind")
    if kind not in KINDS:
        raise ValueError("未知图类")
    if not 1 <= len(req.get("inputs", [])) <= 6:
        raise ValueError("请选择 1–6 个试验或域")
    axis = req.get("axis", "elapsed")
    if axis not in {"elapsed", "date"}:
        raise ValueError("未知时间轴")
    radius = float(req.get("radius", 24))
    if not 0 < radius < 100000:
        raise ValueError("请设置正的分析半径")
    cid = uuid4().hex
    meta = dict(
        id=cid,
        created=datetime.now(timezone.utc).isoformat(),
        kind=kind,
        plot_type=KINDS[kind],
        request=req,
        actual=radius,
        axis=axis,
        version="0.1.0a2",
        status="ok",
        warnings=[],
    )

    def check():
        if cancel is not None and cancel.is_set():
            raise ValueError("已取消")

    with TemporaryDirectory(dir=root, prefix=".render-") as tmp:
        work = Path(tmp) / cid
        work.mkdir()
        png = work / "figure.png"
        if kind == "custom_code":
            if req.get("trusted") is not True:
                raise ValueError("请确认仅运行你信任的代码")
            items = []
            for it in req["inputs"]:
                p = Path(it["path"]).expanduser().resolve()
                if p.is_file():
                    items.append(str(p))
                else:
                    groups = data.scan(p)
                    items.extend(
                        r["path"]
                        for g in groups
                        if g["domain"] == it["domain"]
                        for r in g["records"]
                    )
            req["custom_code"] = req.get("custom_code", custom.EXAMPLE)
            meta["files"] = list(dict.fromkeys(items))
            meta["log"] = custom.run(req["custom_code"], png, meta["files"], cancel=cancel)
            req.pop("trusted", None)
        else:
            if kind not in ("horizontal", "track", "time_series") and len(req["inputs"]) > 1:
                req["inputs"] = req["inputs"][:1]
                meta["warnings"].append("此诊断使用第一个试验")
            sources = meta["sources"] = [source(it, cancel) for it in req["inputs"]]
            for s in sources:
                meta["warnings"] += s["warnings"] + [
                    v["date"] + " " + v["flag"] for v in s["track"] if v["flag"]
                ]
                if s["gaps"]:
                    meta["warnings"].append("已标注缺测断点 " + str(s["gaps"]))
                if axis == "elapsed" and not s["origin"]:
                    raise ValueError("请指定起报时间或切换到实际日期")
            common = data.common(sources, axis)
            spatial = kind not in (
                "track",
                "time_series",
                "time_height",
                "time_radius",
                "time_azimuth",
            )
            if spatial and not common:
                raise ValueError("没有共同输出时次，请切换时间轴")
            stamp = req.get("time")
            if not spatial:
                stamp = None
            if spatial and stamp is None:
                stamp = common[0]
            if spatial and stamp not in common:
                raise ValueError("所选时次不是共同输出时次")
            meta["stamp"] = stamp
            for s in sources:
                s["index"] = (
                    next((i for i, r in enumerate(s["records"]) if r[axis] == stamp), 0)
                    if spatial
                    else 0
                )
            if kind in ("budget", "agradient"):
                s = sources[0]
                j = s["index"]
                if any(v["flag"] for v in s["track"][max(0, j - 2) : j + 3]):
                    raise ValueError(
                        "中心异常影响风暴相对诊断，请检查路径，修正中心或换用 PCC 后重算"
                    )
            if kind not in ("track", "time_series"):
                pts = [
                    v
                    for s in sources
                    for i, v in enumerate(s["track"])
                    if not spatial
                    or i == s["index"]
                    or (kind == "budget" and abs(i - s["index"]) == 1)
                ]
                limit = min(v["limit"] for v in pts)
                if radius > limit:
                    if limit <= 0:
                        raise ValueError("中心处在边界，无法形成完整圆，请修正中心或换域")
                    if req.get("accept_radius") != limit:
                        return dict(
                            status="confirm",
                            limit=limit,
                            requested=radius,
                            affected=[p["date"] for p in pts if p["limit"] < radius],
                        )
                    meta["actual"] = limit
                    meta["warnings"].append(f"已确认将范围从 {radius:g} 缩减到 {limit:g} km")
            if kind == "horizontal" and req.get("field") in ("theta_anomaly", "shear"):
                ref = source(req["reference"], cancel) if req.get("reference") else sources[0]
                meta["reference"] = ref
                if ref["projection"] and not any(s["projection"] for s in sources):
                    meta["warnings"].append("环境参考域使用投影网格标称 DX、DY，未按地图因子校正")
                ref_indices = []
                for s in sources:
                    target = s["records"][s["index"]]["date"]
                    ri = next(
                        (j for j, r in enumerate(ref["records"]) if r["date"] == target), None
                    )
                    if ri is None:
                        raise ValueError("缺少同步参考场 " + target)
                    ref_indices.append(ri)
                meta["ref_indices"] = ref_indices
                limit = min(ref["track"][i]["limit"] for i in ref_indices)
                inner, outer = float(req["inner"]), float(req["outer"])
                if not 0 <= inner < outer:
                    raise ValueError("参考环带需要满足 0 ≤ 内半径 < 外半径，单位 km")
                if outer > limit:
                    if limit <= inner:
                        raise ValueError(f"参考域最大可用外半径为 {limit:g} km，请重选域或调整环带定义")
                    if req.get("accept_outer") != limit:
                        return dict(status="confirm", ring=True, limit=limit, requested=outer)
                    meta["warnings"].append(
                        f"已确认将参考环带外半径从 {outer:g} km 缩减到 {limit:g} km"
                    )
                    outer = limit
                meta.update(ring=[inner, outer], ring_quantity="radius", ring_unit="km")
            check()
            values = draw(meta, png, check)
            np.savez_compressed(work / "values.npz", **values)
        check()
        (work / "manifest.json").write_text(
            json.dumps(meta, ensure_ascii=False, allow_nan=False, indent=2), encoding="utf8"
        )
        with lock(root):
            check()
            work.rename(root / cid)
    return meta
