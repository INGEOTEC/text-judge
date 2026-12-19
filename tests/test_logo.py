"""The logo files in quarto/logo/ and the README header that shows them."""
import re
import xml.etree.ElementTree as ET
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parent.parent
LOGO = ROOT / "quarto" / "logo"
SVG_NS = "http://www.w3.org/2000/svg"

FILES = {
    "logo": "text-judge-logo.svg",
    "negative": "text-judge-logo-negative.svg",
    "mono": "text-judge-logo-mono.svg",
    "symbol": "text-judge-symbol.svg",
}
COLOURS = {
    "logo": {"#6d28d9", "#14b8a6", "#1e1b4b"},
    "negative": {"#c4b5fd", "#2dd4bf", "#ffffff"},
    "mono": {"#1e1b4b"},
    "symbol": {"#6d28d9", "#14b8a6"},
}
FULL = ["logo", "negative", "mono"]


def read(kind):
    return (LOGO / FILES[kind]).read_text(encoding="utf-8")


def root_of(kind):
    return ET.fromstring(read(kind))


def test_directory_holds_exactly_the_four_svgs_and_the_readme():
    names = sorted(p.name for p in LOGO.iterdir())
    assert names == sorted(list(FILES.values()) + ["README.md"])


@pytest.mark.parametrize("kind", FILES)
def test_root_is_an_accessible_svg(kind):
    root = root_of(kind)
    assert root.tag == f"{{{SVG_NS}}}svg"
    assert root.get("role") == "img"
    assert root.get("aria-label") == "text-judge"
    for attr in ("viewBox", "width", "height"):
        assert root.get(attr)


def test_symbol_viewbox():
    assert root_of("symbol").get("viewBox") == "0 0 100 100"


def test_logo_files_share_a_viewbox_of_height_100_and_width_over_250():
    boxes = {root_of(k).get("viewBox") for k in FULL}
    assert len(boxes) == 1
    x, y, w, h = (float(v) for v in boxes.pop().split())
    assert (x, y, h) == (0, 0, 100)
    assert w > 250
    for k in FULL:
        root = root_of(k)
        assert float(root.get("width")) == w
        assert float(root.get("height")) == 100


@pytest.mark.parametrize("kind", FILES)
def test_colours(kind):
    found = {c.lower() for c in re.findall(r"#[0-9a-fA-F]{6}", read(kind))}
    assert found == COLOURS[kind]


@pytest.mark.parametrize("kind", FILES)
def test_no_text_image_script_style_or_external_reference(kind):
    text = read(kind)
    tags = {el.tag.rsplit("}", 1)[-1] for el in root_of(kind).iter()}
    assert not tags & {"text", "image", "script", "style"}
    assert "href" not in text
    assert text.replace(SVG_NS, "").count("http") == 0


def test_symbol_is_three_violet_lines_and_one_teal_check_inside_the_margin():
    root = root_of("symbol")
    paths = [el for el in root.iter() if el.tag == f"{{{SVG_NS}}}path"]
    strokes = [p.get("stroke") for p in paths]
    assert sorted(strokes) == ["#14b8a6", "#6d28d9", "#6d28d9", "#6d28d9"]
    for p in paths:
        numbers = [float(n) for n in re.findall(r"-?\d+(?:\.\d+)?", p.get("d"))]
        assert all(10 <= n <= 90 for n in numbers)


@pytest.mark.parametrize("kind", FULL)
def test_logo_has_the_symbol_and_one_name_path_at_baseline_62(kind):
    root = root_of(kind)
    fills = [el for el in root.iter() if el.get("fill") not in (None, "none")]
    assert len(fills) == 1
    d = fills[0].get("d")
    assert d.startswith("M")
    # the hyphen of Inter Bold at 34 px: top and bottom
    assert "49.83" in d and "53.82" in d


def test_readme_opens_with_the_picture_block():
    readme = (ROOT / "README.md").read_text(encoding="utf-8")
    head = readme.split("# text-judge", 1)[0]
    assert readme.startswith('<p align="center">')
    assert "<picture>" in head and "</picture>" in head
    assert 'srcset="quarto/logo/text-judge-logo-negative.svg"' in head
    assert 'src="quarto/logo/text-judge-logo.svg"' in head
    assert (ROOT / "quarto/logo/text-judge-logo-negative.svg").exists()
    assert (ROOT / "quarto/logo/text-judge-logo.svg").exists()


def test_logo_readme_names_files_palette_and_font():
    text = (LOGO / "README.md").read_text(encoding="utf-8")
    for name in FILES.values():
        assert name in text
    for colour in ("#6d28d9", "#14b8a6", "#1e1b4b", "#c4b5fd", "#2dd4bf", "#ffffff"):
        assert colour in text
    assert re.search(r"Inter Bold \(version \d+\.\d+", text)
