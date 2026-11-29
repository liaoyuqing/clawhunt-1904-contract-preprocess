"""Generate the five single-page contracts used by the AC1 aggregation test."""
from __future__ import annotations

from pathlib import Path

from tools.make_fixtures import CLAUSES, FIXTURES, TITLE, canonicalize_docx


def build_one(path: Path, index: int) -> None:
    from docx import Document
    from docx.shared import Pt

    document = Document()
    style = document.styles["Normal"]
    style.font.name = "SimHei"
    style.font.size = Pt(11)
    document.add_heading(f"{TITLE} 第 {index} 份", level=1)
    document.add_paragraph(f"本文件为第 {index} 份虚构合同，共 1 页，内容均为虚构样例。")
    for clause in CLAUSES:
        document.add_paragraph(clause)
    path.parent.mkdir(parents=True, exist_ok=True)
    document.save(str(path))
    canonicalize_docx(path)


def build_all() -> list[Path]:
    created: list[Path] = []
    for index in range(1, 6):
        path = FIXTURES / f"contract_{index:02d}.docx"
        build_one(path, index)
        created.append(path)
    return created


if __name__ == "__main__":
    for item in build_all():
        print(f"{item.name} {item.stat().st_size} bytes")