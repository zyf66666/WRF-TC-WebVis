"""Record the inputs to a drawing and compare them with the saved parent card."""
from pathlib import Path
import hashlib
import json

from wrf_processing_v3 import data
from ..storage import board


def select(item, check=None):
    groups = data.scan(item["path"], item.get("origin") or None, item.get("spacing"), check)
    domain = item.get("domain")
    if domain is None and len(groups) == 1:
        domain = groups[0]["domain"]
    group = next((v for v in groups if v["domain"] == domain), None)
    if group is None:
        raise ValueError("选择的域不存在")
    records = group["records"]
    start, end = item.get("start"), item.get("end")
    selected = []
    for record in records:
        if check is not None:
            check()
        if (not start or record["date"] >= start) and (not end or record["date"] <= end):
            selected.append(record)
    if not selected:
        raise ValueError("所选范围没有实际记录")
    group["records"] = selected
    return group, records


def _stat(file):
    state = Path(file["path"]).stat()
    if (state.st_size, state.st_mtime_ns) != (file["size"], file["mtime_ns"]):
        raise ValueError("计算期间输入发生变化，请重新检查文件")


def _digest(file, check):
    digest = hashlib.sha256()
    check()
    with Path(file["path"]).open("rb") as f:
        while True:
            check()
            block = f.read(2**20)
            if not block:
                break
            digest.update(block)
    check()
    _stat(file)
    return digest.hexdigest()


def verify_unchanged(snapshot, check):
    """Reject a race during tracking, plotting or trusted script execution."""
    for f in snapshot["files"]:
        check()
        _stat(f)
        if "sha256" in f and _digest(f, check) != f["sha256"]:
            raise ValueError("计算期间输入内容发生变化，请重新检查文件")


def _comparison(old, new, check):
    check()
    if not (
        isinstance(old, dict) and old.get("schema") == 1 and old.get("selections")
        and old.get("mode") in ("quick", "sha256")
        and isinstance(old.get("files"), list) and old["files"]
        and all(
            isinstance(f, dict) and isinstance(f.get("path"), str)
            and {"size", "mtime_ns"} <= f.keys()
            and (old["mode"] != "sha256" or f.get("sha256"))
            for f in old["files"]
        )
    ):
        return "unverified", "来源未验证。旧图没有足够的输入记录，无法确认文件与上次相同。"
    before = {f["path"]: f for f in old["files"]}
    now = {f["path"]: f for f in new["files"]}
    changes = []
    for path in sorted(before.keys() | now.keys()):
        check()
        name = Path(path).name
        if path not in before:
            changes.append(f"新增文件 {name}")
        elif path not in now:
            changes.append(f"不再使用 {name}")
        else:
            for key, label in (("size", "大小"), ("mtime_ns", "修改时间"), ("sha256", "SHA-256")):
                if key in before[path] and before[path][key] != now[path].get(key):
                    changes.append(f"{name} 的{label}变化")
    if old["selections"] != new["selections"]:
        changes.append("所选记录、网格、起报时间或定位方法变化")
    if changes:
        more = f" 等 {len(changes)} 处" if len(changes) > 4 else ""
        return "changed", "输入来源变化。" + "，".join(changes[:4]) + more
    return "matched", "完整摘要一致" if old["mode"] == "sha256" else "来源快速检查一致"


def prepare(root, req, meta, check):
    """Scan once. Never trust file metadata or digests supplied by the browser."""
    check()
    code = meta["kind"] == "custom_code"
    parent_id = req.pop("redraw_of", None)
    acceptance = req.pop("accept_source", None)
    parent = board.read_card(root, parent_id) if parent_id is not None else None
    previous = parent.get("provenance") if parent else None
    mode = req.get("verification", "quick")
    if mode not in ("quick", "sha256"):
        raise ValueError("来源核验请选择 quick 或 sha256")
    if isinstance(previous, dict) and previous.get("mode") == "sha256":
        mode = "sha256"
    req["verification"] = mode
    items = [(it, "input") for it in req["inputs"]]
    if meta["kind"] == "horizontal" and req.get("field") in ("theta_anomaly", "shear") and req.get("reference"):
        items.append((req["reference"], "reference"))

    selections, groups, files = [], [], {}
    for index, (item, role) in enumerate(items):
        check()
        s, all_records = select(item, check)
        groups.append(s)
        selected = []
        for r in s["records"]:
            check()
            selected.append(dict(path=r["path"], index=r["i"], date=r["date"], elapsed=r["elapsed"]))
        selection = {k: s[k] for k in ("source", "domain", "dx", "dy", "nz", "projection", "origin")}
        selection.update(role=role, shape=list(s["shape"]),
                         method=None if code else item.get("method", "min"),
                         records=selected)
        selections.append(selection)
        # FILES intentionally keeps the full domain even if RECORDS is filtered.
        for r in all_records if code else s["records"]:
            check()
            path = r["path"]
            if path not in files:
                files[path] = dict(path=path, size=r["size"], mtime_ns=r["mtime"])
        if code:
            meta.setdefault("selected_records", []).extend(
                dict(r, input=index, domain=s["domain"]) for r in selection["records"]
            )
    if code:
        meta["files"] = list(files)
    for f in files.values():
        check()
        _stat(f)
        if mode == "sha256":
            f["sha256"] = _digest(f, check)
    snapshot = meta["provenance"] = dict(schema=1, mode=mode, selections=selections,
                                         files=sorted(files.values(), key=lambda f: f["path"]))
    if parent:
        status, detail = _comparison(previous, snapshot, check)
        if status != "matched":
            # A confirmation applies only to this immutable parent and exact rescan.
            payload = json.dumps([parent_id, previous, snapshot], sort_keys=True).encode("utf8")
            token = hashlib.sha256(payload).hexdigest()
            if acceptance != token:
                return dict(status="confirm", source=True, reason=status, detail=detail, token=token)
            meta["warnings"].append(detail + " 已确认使用当前输入生成新图。")
        meta["redraw"] = dict(parent=parent_id, status=status, confirmed=status != "matched",
                              detail=detail, parent_version=parent.get("version"),
                              parent_build=parent.get("build_id"))
        if parent.get("build_id") != meta["build_id"]:
            meta["warnings"].append("原图的构建版本不同或未知，请对照原图检查结果。")
    check()
    return groups
