"""Deterministically regenerate the fictional fixtures in tests/fixtures.

Every fixture is invented: no real company, person, address or account appears.
The generated files are committed, so the test suite never needs this script
(or a system font) to run; it is shipped so reviewers can see exactly how the
skewed and quarter-turned scans were produced.

Usage::

    python tools/make_fixtures.py            # rewrite tests/fixtures
    python tools/make_fixtures.py --check    # verify committed files match
"""
from __future__ import annotations

import argparse
import hashlib
import sys
import zipfile
from pathlib import Path

import cv2
import numpy as np
from PIL import Image, ImageDraw, ImageFont

ROOT = Path(__file__).resolve().parents[1]
FIXTURES = ROOT / "tests" / "fixtures"

PAGE_W, PAGE_H = 1654, 2339  # A4 at 200 DPI
SKEW_DEG = 3.0
FONT_CANDIDATES = (
    r"C:\Windows\Fonts\simhei.ttf",
    "/usr/share/fonts/truetype/noto/NotoSansCJK-Regular.ttc",
    "/usr/share/fonts/opentype/noto/NotoSansCJK-Regular.ttc",
    "/usr/share/fonts/truetype/dejavu/DejaVuSans.ttf",
)

TITLE = "会员空间服务合同（虚构样例）"
CLAUSES = [
    "第一条 服务内容：乙方为甲方提供会员空间场地使用、活动策划与资源对接服务。",
    "第二条 费用与结算：年度服务费按季度结算，逾期按日万分之五计违约金。",
    "第三条 保密义务：双方对合作中获知的商业信息承担保密义务，期限三年。",
    "第四条 违约责任：任一方违约应赔偿对方因此遭受的直接损失。",
    "第五条 不可抗力：因不可抗力不能履行的，应及时通知对方并提供证明。",
    "第六条 争议解决：争议提交甲方所在地有管辖权的人民法院诉讼解决。",
]


def _font(size: int) -> ImageFont.FreeTypeFont:
    for candidate in FONT_CANDIDATES:
        if Path(candidate).is_file():
            return ImageFont.truetype(candidate, size)
    raise SystemExit("no CJK font found; install Noto Sans CJK")


def render_page(page_no: int, total: int) -> np.ndarray:
    """One upright scan-like page: white paper with dense CJK text lines."""
    canvas = Image.new("L", (PAGE_W, PAGE_H), 255)
    draw = ImageDraw.Draw(canvas)
    draw.text((170, 150), TITLE, font=_font(44), fill=0)
    draw.text((170, 230), f"第 {page_no} 页 / 共 {total} 页", font=_font(28), fill=0)
    body = _font(34)
    y = 330
    for block in range(5):
        for clause in CLAUSES:
            draw.text((170, y), clause, font=body, fill=0)
            y += 58
        y += 80
    return np.array(canvas, dtype=np.uint8)


def _scan_noise(image: np.ndarray, seed: int, sigma: float = 6.0) -> np.ndarray:
    """Deterministic scanner noise: gaussian grain plus a light blur."""
    rng = np.random.default_rng(seed)
    grain = rng.normal(0.0, sigma, image.shape)
    noisy = np.clip(image.astype(np.float32) + grain, 0, 255).astype(np.uint8)
    return cv2.GaussianBlur(noisy, (3, 3), 0)


def _rotate(image: np.ndarray, degrees: float, border: int = 255) -> np.ndarray:
    height, width = image.shape[:2]
    matrix = cv2.getRotationMatrix2D((width / 2.0, height / 2.0), degrees, 1.0)
    return cv2.warpAffine(
        image,
        matrix,
        (width, height),
        flags=cv2.INTER_CUBIC,
        borderMode=cv2.BORDER_CONSTANT,
        borderValue=border,
    )


def build_skewed(seed: int = 1904) -> np.ndarray:
    """A scan page genuinely rotated by 3.0 degrees."""
    upright = render_page(1, 1)
    tilted = _rotate(upright, -SKEW_DEG)
    return _scan_noise(tilted, seed)


def build_rotated(seed: int = 1905) -> np.ndarray:
    """A scan page fed in a quarter turn clockwise from upright."""
    upright = render_page(1, 1)
    turned = cv2.rotate(upright, cv2.ROTATE_90_CLOCKWISE)
    return _scan_noise(turned, seed)


def build_clean(seed: int = 1906) -> np.ndarray:
    """A clean upright page that must not be rotated by the pipeline."""
    return _scan_noise(render_page(1, 1), seed, sigma=4.0)


def build_docx(path: Path, pages: int = 5) -> None:
    """A five-page DOCX with one explicit page break between pages."""
    from docx import Document
    from docx.enum.text import WD_BREAK
    from docx.shared import Pt

    document = Document()
    style = document.styles["Normal"]
    style.font.name = "SimHei"
    style.font.size = Pt(11)
    for page_no in range(1, pages + 1):
        document.add_heading(f"{TITLE} 第 {page_no} 页", level=1)
        document.add_paragraph(f"本合同共 {pages} 页，本页为第 {page_no} 页，内容均为虚构样例。")
        for clause in CLAUSES:
            document.add_paragraph(clause)
        if page_no != pages:
            document.add_paragraph().add_run().add_break(WD_BREAK.PAGE)
    path.parent.mkdir(parents=True, exist_ok=True)
    document.save(str(path))


def write_image(path: Path, array: np.ndarray) -> str:
    path.parent.mkdir(parents=True, exist_ok=True)
    Image.fromarray(array, mode="L").save(path, format="PNG")
    return hashlib.sha256(path.read_bytes()).hexdigest()[:16]


def canonicalize_docx(path: Path) -> None:
    """Rewrite the DOCX zip with fixed member timestamps.

    python-docx stamps each archive member with the current time, so the same
    content produces different bytes on every run. Pinning the timestamps makes
    the committed fixtures byte-stable and lets --check detect real drift.
    """
    FIXED = (1980, 1, 1, 0, 0, 0)
    with zipfile.ZipFile(path) as source:
        members = [(info.filename, source.read(info.filename)) for info in source.infolist()]
    with zipfile.ZipFile(path, "w", zipfile.ZIP_DEFLATED) as target:
        for name, payload in members:
            info = zipfile.ZipInfo(name, date_time=FIXED)
            info.compress_type = zipfile.ZIP_DEFLATED
            info.external_attr = 0o600 << 16
            target.writestr(info, payload)


def build_all() -> dict[str, str]:
    digests: dict[str, str] = {}
    digests["scan_skew_3deg.png"] = write_image(FIXTURES / "scan_skew_3deg.png", build_skewed())
    digests["scan_rotated_90deg.png"] = write_image(
        FIXTURES / "scan_rotated_90deg.png", build_rotated()
    )
    digests["scan_clean.png"] = write_image(FIXTURES / "scan_clean.png", build_clean())
    docx_path = FIXTURES / "contract_5page.docx"
    build_docx(docx_path, pages=5)
    canonicalize_docx(docx_path)
    digests["contract_5page.docx"] = hashlib.sha256(docx_path.read_bytes()).hexdigest()[:16]
    return digests


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--check", action="store_true", help="compare with committed files")
    args = parser.parse_args(argv)
    before = {
        p.name: hashlib.sha256(p.read_bytes()).hexdigest()
        for p in FIXTURES.glob("*")
        if p.is_file()
    }
    digests = build_all()
    for name, digest in sorted(digests.items()):
        print(f"{name:26s} sha256:{digest}")
    if args.check:
        after = {
            p.name: hashlib.sha256(p.read_bytes()).hexdigest()
            for p in FIXTURES.glob("*")
            if p.is_file()
        }
        changed = [n for n in sorted(set(before) | set(after)) if before.get(n) != after.get(n)]
        if changed:
            print("CHANGED: " + ", ".join(changed))
            return 1
        print(f"FIXTURES_STABLE={len(after)}")
    return 0


if __name__ == "__main__":
    sys.exit(main())