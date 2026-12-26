"""Keep the bilingual walkthrough and the three issue entry points usable."""

from pathlib import Path
import re
from urllib.parse import unquote, urlsplit

import pytest


ROOT = Path(__file__).resolve().parents[1]
DOCS = ROOT / "docs"
TEMPLATES = ROOT / ".github" / "ISSUE_TEMPLATE"
TEMPLATE_SECTIONS = {
    "science.md": ("最小复现", "科学参数", "预期结果与参考", "实际结果", "分享前检查"),
    "installation-ui.md": ("运行环境", "复现步骤", "预期结果", "实际结果", "分享前检查"),
    "feature.md": ("使用场景", "当前做法", "期望行为", "验收方式", "分享前检查"),
}
GUIDES = (DOCS / "quickstart-zh.md", DOCS / "quickstart-en.md")
LINK = re.compile(r"!?\[[^\]\n]*\]\(([^)\s]+)\)")


def read_text(path):
    assert path.is_file(), f"Missing support file {path.relative_to(ROOT)}"
    return path.read_text(encoding="utf-8")


@pytest.mark.parametrize("guide", GUIDES, ids=lambda path: path.stem)
def test_quickstart_matches_the_synthetic_horizontal_workflow(guide):
    text = read_text(guide)
    for item in (
        "载入双分辨率示例", "水平图", "10 m 风速", "T + 15 分钟", "运行出图",
        "2024-08-01", "00:15:00", "6 km", "26.846", "manifest.json", "values.npz",
        "array-scope.md", "install.md",
    ):
        assert item in text, item
    assert re.search(r"!\[[^\]]+\]\(images/quickstart\.png\)", text)
    alternate = next(path.name for path in GUIDES if path != guide)
    assert alternate in text


@pytest.mark.parametrize("filename", TEMPLATE_SECTIONS)
def test_issue_template_exposes_its_questions_and_privacy_check(filename):
    text = read_text(TEMPLATES / filename)
    header, front_matter, body = text.split("---", 2)
    assert not header
    for field in ("name", "about", "title"):
        assert re.search(rf"^{field}:\s*\S+", front_matter, re.MULTILINE)
    for heading in TEMPLATE_SECTIONS[filename]:
        assert f"## {heading}\n" in body
    assert "令牌" in body and "完整看板" in body


def test_reporting_example_is_linked_and_scoped_to_synthetic_data():
    guide = read_text(DOCS / "reporting.md")
    contributing = read_text(ROOT / "CONTRIBUTING.md")
    assert "docs/reporting.md" in contributing
    for item in ("合成", "26.846", "30.233", "令牌", "完整看板", "build_id"):
        assert item in guide, item
    for filename in TEMPLATE_SECTIONS:
        assert f".github/ISSUE_TEMPLATE/{filename}" in contributing


def test_support_docs_relative_links_resolve():
    paths = [
        ROOT / "CONTRIBUTING.md",
        DOCS / "reporting.md",
        *GUIDES,
        *(TEMPLATES / filename for filename in TEMPLATE_SECTIONS),
    ]
    for path in paths:
        for href in LINK.findall(read_text(path)):
            target = urlsplit(href)
            if target.scheme or target.netloc or not target.path:
                continue
            local = path.parent / unquote(target.path)
            assert local.exists(), f"{path.relative_to(ROOT)}: {href}"
            if path in GUIDES and target.path == "images/quickstart.png":
                assert local.read_bytes().startswith(b"\x89PNG\r\n\x1a\n")
