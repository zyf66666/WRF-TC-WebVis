"""Read and export immutable cards published by renaming their directories."""

from contextlib import contextmanager
from datetime import datetime
import json
from os import SEEK_END
from pathlib import Path
import re
import struct
import zipfile

from PIL import Image
import portalocker

ID = re.compile("[0-9a-f]{32}")
FILES = ("manifest.json", "figure.png", "values.npz")
PNG_END = b"\x00\x00\x00\x00IEND\xaeB\x60\x82"


class CorruptCard(ValueError):
    """A published card cannot be displayed or exported."""


class ExportConflict(ValueError):
    def __init__(self, omitted, available):
        super().__init__(
            "看板已变化或包含损坏图卡，请重新查看导出范围。"
            if available else "看板没有可导出的正常图卡。"
        )
        self.omitted = omitted
        self.available = available


@contextmanager
def lock(root, shared=False, timeout=10):
    flags = (portalocker.LOCK_SH if shared else portalocker.LOCK_EX) | portalocker.LOCK_NB
    with portalocker.Lock(str(root / ".board.lock"), mode="a+b", timeout=timeout, flags=flags):
        yield


def _file(folder, name):
    path = folder / name
    if path.is_symlink() or not path.is_file():
        raise CorruptCard(f"{name} 缺失或不是常规文件")
    return path


def _input(item, *, requires_domain=True):
    if (
        not isinstance(item, dict)
        or not isinstance(item.get("path"), str)
        or not item["path"]
    ):
        return False
    domain = item.get("domain")
    if domain is None:
        return not requires_domain
    return isinstance(domain, str) and bool(domain)


def _manifest(folder):
    path = _file(folder, "manifest.json")
    try:
        card = json.loads(path.read_text(encoding="utf-8"))
        # The list endpoint serializes the manifest as UTF-8 JSON.
        json.dumps(card, allow_nan=False, ensure_ascii=False).encode("utf-8")
    except (OSError, ValueError, RecursionError) as exc:
        raise CorruptCard("manifest.json 无法读取或不是有效的 UTF-8 JSON") from exc
    if (
        not isinstance(card, dict)
        or card.get("id") != folder.name
        or not isinstance(card.get("kind"), str)
        or not card["kind"]
        or card.get("status", "ok") != "ok"
    ):
        raise CorruptCard("manifest.json 的图卡编号、类型或状态不合法")
    try:
        datetime.fromisoformat(card["created"])
    except (KeyError, TypeError, ValueError) as exc:
        raise CorruptCard("manifest.json 缺少有效的创建时间") from exc
    request = card.get("request")
    inputs = request.get("inputs") if isinstance(request, dict) else None
    requires_domain = card["kind"] != "custom_code"
    if (
        not isinstance(inputs, list)
        or not inputs
        or not all(_input(item, requires_domain=requires_domain) for item in inputs)
        or request.get("kind", card["kind"]) != card["kind"]
        or (request.get("reference") is not None and not _input(request["reference"]))
    ):
        raise CorruptCard("manifest.json 的绘图请求或试验设置不合法")
    sources = card.get("sources")
    if sources is not None and (
        not isinstance(sources, list)
        or not all(
            isinstance(source, dict)
            and isinstance(source.get("label"), str)
            and isinstance(source.get("track"), list)
            for source in sources
        )
    ):
        raise CorruptCard("manifest.json 的数据源或轨迹结构不合法")
    warnings = card.get("warnings")
    if warnings is not None and (
        not isinstance(warnings, list) or not all(isinstance(w, str) for w in warnings)
    ):
        raise CorruptCard("manifest.json 的警告列表不合法")
    return card


def _read_card(folder):
    if folder.is_symlink() or not folder.is_dir():
        raise CorruptCard("图卡目录缺失或不是常规目录")
    card = _manifest(folder)
    figure = _file(folder, "figure.png")
    try:
        with figure.open("rb") as stream:
            stream.seek(-len(PNG_END), SEEK_END)
            if stream.read(len(PNG_END)) != PNG_END:
                raise OSError("缺少完整的 PNG 结束块")
            with Image.open(stream, formats=["PNG"]) as image:
                image.verify()
    except (OSError, SyntaxError, ValueError, struct.error, Image.DecompressionBombError) as exc:
        raise CorruptCard("figure.png 无法读取或已经损坏") from exc
    values = folder / "values.npz"
    if card["kind"] != "custom_code" or values.exists() or values.is_symlink():
        _file(folder, "values.npz")
        try:
            with zipfile.ZipFile(values) as archive:
                names = archive.namelist()
                if not names or not all(name.endswith(".npy") for name in names):
                    raise CorruptCard("values.npz 缺少可用的数组目录")
        except (OSError, UnicodeError, zipfile.BadZipFile) as exc:
            raise CorruptCard("values.npz 无法读取或已经损坏") from exc
    return card


def read_card(root, cid):
    """Return one valid manifest, preserving all its fields."""
    if not isinstance(cid, str) or not ID.fullmatch(cid):
        raise FileNotFoundError("图卡不存在")
    folder = root / cid
    with lock(root, True):
        if not folder.exists() and not folder.is_symlink():
            raise FileNotFoundError("图卡不存在")
        return _read_card(folder)


def _inventory(root):
    good, bad = [], []
    for folder in sorted(root.iterdir()):
        if not ID.fullmatch(folder.name):
            continue
        try:
            good.append(_read_card(folder))
        except (CorruptCard, OSError) as exc:
            reason = str(exc) if isinstance(exc, CorruptCard) else "无法读取图卡目录或文件"
            bad.append(dict(id=folder.name, reason=reason))
    good.sort(key=lambda card: card["created"], reverse=True)
    return good, bad


def cards(root):
    with lock(root, True):
        good, bad = _inventory(root)
    return good + [dict(entry, status="corrupt") for entry in bad]


def export(root, dest, *, omit=()):
    with lock(root, True):
        good, bad = _inventory(root)
    if set(omit) != {entry["id"] for entry in bad} or (bad and not good):
        raise ExportConflict(bad, len(good))
    # Published cards are immutable. Compression can run while a new card is published.
    with zipfile.ZipFile(dest, "w", zipfile.ZIP_DEFLATED) as archive:
        for card in good:
            cid = card["id"]
            folder = root / cid
            for name in FILES:
                if name == "values.npz" and card["kind"] == "custom_code" and not (folder / name).exists():
                    continue
                archive.write(_file(folder, name), f"{cid}/{name}")
        if bad:
            archive.writestr(
                "omitted.json", json.dumps({"omitted": bad}, ensure_ascii=False, indent=2)
            )
