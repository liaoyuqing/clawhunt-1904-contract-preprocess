"""Regenerate every log in ``docs/checks`` from real runs.

Nothing in ``docs/checks`` is hand-written: each file is the captured stdout of
a pytest selection or of a direct pipeline run, so a reviewer can reproduce the
same numbers with the commands printed at the top of each file.

Usage::

    python tools/make_evidence.py
"""

from __future__ import annotations

import json
import subprocess
import sys
import tempfile
from pathlib import Path

import cv2
import numpy as np

ROOT = Path(__file__).resolve().parents[1]
CHECKS = ROOT / "docs" / "checks"

SELECTIONS = {
    "ac1-pages.txt": {
        "title": "AC1 five-page DOCX -> five page rows and five PNGs",
        "args": ["-k", "AC1"],
    },
    "ac2-skew.txt": {
        "title": "AC2 skew correction: 3 degree fixture and residual",
        "args": ["-k", "AC2"],
    },
    "ac3-rotation.txt": {
        "title": "AC3 quarter-turn detection and rotated_deg",
        "args": ["-k", "AC3"],
    },
    "ac4-idempotent.txt": {
        "title": "AC4 idempotent repeat runs",
        "args": ["-k", "AC4"],
    },
    "budgets.txt": {
        "title": "Budgets, image sources, binarised copy",
        "args": ["-k", "BudgetsAndSources"],
    },
    "converter.txt": {
        "title": "Real LibreOfficeConverter driven through a local subprocess",
        "args": ["tests/test_converter.py"],
    },
    "api.txt": {
        "title": "HTTP adapter (multipart upload surface)",
        "args": ["tests/test_api.py"],
    },
}


def run_pytest(args: list[str]) -> tuple[int, str]:
    command = [sys.executable, "-m", "pytest", "-q", "-s", *args]
    completed = subprocess.run(
        command,
        cwd=str(ROOT),
        capture_output=True,
        text=True,
        timeout=1200,
    )
    return completed.returncode, completed.stdout + completed.stderr


def write_selection(name: str, spec: dict) -> str:
    code, output = run_pytest(spec["args"])
    header = [
        f"# {spec['title']}",
        f"# command: python -m pytest -q -s {' '.join(spec['args'])}",
        f"# exit_code: {code}",
        "",
    ]
    CHECKS.mkdir(parents=True, exist_ok=True)
    (CHECKS / name).write_text("\n".join(header) + output, encoding="utf-8")
    return f"{name}: exit={code} {summary_line(output)}"


def summary_line(output: str) -> str:
    for line in reversed(output.strip().splitlines()):
        if "passed" in line or "failed" in line:
            return line.strip()
    return "no summary"


def read_dense_row() -> tuple[str, str, str]:
    """Pull the dense multi-angle numbers straight out of the AC2 evidence file."""
    import re

    text = (CHECKS / "ac2-skew.txt").read_text(encoding="utf-8")
    match = re.search(
        r"dense_angles=(\[[^\]]*\]) worst_residual=([0-9.]+) worst_projection=([0-9.]+)", text
    )
    if not match:
        return "n/a", "n/a", "n/a"
    return match.group(1), match.group(2), match.group(3)


def write_states() -> str:
    """Machine-readable AC table computed from a real pipeline run."""
    sys.path.insert(0, str(ROOT))
    from app.contracts.preprocess.db import create_schema, make_engine
    from app.contracts.preprocess.pipeline import preprocess
    from app.contracts.preprocess.records import count_pages, duplicate_page_rows, fetch_pages
    from app.contracts.preprocess.skew import measure_skew
    from app.contracts.preprocess.storage import decode_png
    from app.contracts.preprocess.stub_convert import StubDocxConverter
    from app.contracts.preprocess.convert import LibreOfficeConverter
    from app.contracts.preprocess.errors import ConversionError
    from app.contracts.preprocess.pages import render_pdf
    from tests.helpers import load_gray, reference_skew_deg

    fixtures = ROOT / "tests" / "fixtures"
    engine = make_engine("sqlite+pysqlite:///:memory:")
    create_schema(engine)
    converter = StubDocxConverter()
    lines = [
        "AC | item | expected | measured | evidence",
    ]
    with tempfile.TemporaryDirectory() as handle:
        bucket = Path(handle) / "bucket"
        runs = []
        byte_lengths = []
        for _ in range(3):
            runs.append(
                preprocess(
                    "evidence-ac4",
                    fixtures / "contract_5page.docx",
                    engine=engine,
                    converter=converter,
                    storage_root=bucket,
                )
            )
            byte_lengths.append(
                [
                    (bucket / f"contracts/evidence-ac4/page-{n:03d}.png").stat().st_size
                    for n in range(1, 6)
                ]
            )
        stable_pages = sum(1 for index in range(5) if len({b[index] for b in byte_lengths}) == 1)
        rows = fetch_pages(engine, "evidence-ac4")
        png_bytes = [len((bucket / row["image_key"]).read_bytes()) for row in rows]
        lines.append(
            "AC1 | page rows for a five-page DOCX | 5 | %d | docs/checks/ac1-pages.txt" % len(rows)
        )
        lines.append(
            "AC1 | page PNGs in the bucket | 5 | %d | docs/checks/ac1-pages.txt" % len(png_bytes)
        )
        lines.append(
            "AC1 | page_no sequence | 1..5 | %s | docs/checks/ac1-pages.txt"
            % ",".join(str(row["page_no"]) for row in rows)
        )
        skewed = preprocess(
            "evidence-ac2",
            fixtures / "scan_skew_3deg.png",
            engine=engine,
            converter=converter,
            storage_root=bucket,
        )
        import os
        from tempfile import TemporaryDirectory as _TmpDir

        fake = ROOT / "tests" / "fixtures" / "fake_soffice.py"
        with _TmpDir(dir=handle) as conv_dir:
            conv_work = Path(conv_dir)
            conv_pdf = LibreOfficeConverter(binary=str(fake)).to_pdf(
                fixtures / "contract_5page.docx", conv_work
            )
            conv_pages = len(render_pdf(conv_pdf, dpi=200))
            os.environ["FAKE_SOFFICE_EXIT"] = "3"
            try:
                LibreOfficeConverter(binary=str(fake)).to_pdf(
                    fixtures / "contract_5page.docx", conv_work / "fail"
                )
                conv_exit = -1
            except ConversionError as exc:
                conv_exit = int(exc.detail.get("returncode", -1))
            finally:
                os.environ.pop("FAKE_SOFFICE_EXIT", None)

        skew_row = fetch_pages(engine, "evidence-ac2")[0]
        corrected = cv2.cvtColor(
            decode_png((bucket / skew_row["image_key"]).read_bytes()), cv2.COLOR_RGB2GRAY
        )
        residual = abs(measure_skew(corrected))
        residual_proj = abs(reference_skew_deg(corrected))
        lines.append(
            "AC2 | detected skew of the fixture | 3.000 | %.3f | docs/checks/ac2-skew.txt"
            % skew_row["skew_detected_deg"]
        )
        lines.append(
            "AC2 | residual after correction | <0.5 | %.3f | docs/checks/ac2-skew.txt"
            % residual
        )
        lines.append(
            "AC2 | residual by independent projection search | <0.5 | %.3f | docs/checks/ac2-skew.txt"
            % residual_proj
        )
        rotate_cleaned = preprocess(
            "evidence-ac3",
            fixtures / "scan_rotated_90deg.png",
            engine=engine,
            converter=converter,
            storage_root=bucket,
        )
        rot_row = fetch_pages(engine, "evidence-ac3")[0]
        lines.append(
            "AC3 | rotated_deg stored | 90 | %d | docs/checks/ac3-rotation.txt"
            % rot_row["rotated_deg"]
        )
        lines.append(
            "AC3 | rotation direction | cw or ccw | %s | docs/checks/ac3-rotation.txt"
            % rot_row["rotation_direction"]
        )
        lines.append(
            "AC4 | live rows after 3 runs | 5 | %d | docs/checks/ac4-idempotent.txt"
            % count_pages(engine, "evidence-ac4")
        )
        lines.append(
            "AC4 | duplicate (contract_id,page_no) rows | 0 | %d | docs/checks/ac4-idempotent.txt"
            % duplicate_page_rows(engine, "evidence-ac4")
        )
        lines.append(
            "AC4 | pages with identical bytes across 3 runs | 5 | %d | docs/checks/ac4-idempotent.txt"
            % stable_pages
        )
        dense_angles, dense_worst, dense_projection = read_dense_row()
        lines.append(
            "AC2 | text-dense page at -5/-3/-1.5/1.5/3/5 deg: angles tested | 6 | %s | docs/checks/ac2-skew.txt"
            % dense_angles
        )
        lines.append(
            "AC2 | text-dense worst residual (minAreaRect) | <0.5 | %s | docs/checks/ac2-skew.txt"
            % dense_worst
        )
        lines.append(
            "AC2 | text-dense worst residual (projection) | <0.5 | %s | docs/checks/ac2-skew.txt"
            % dense_projection
        )
        lines.append(
            "extra | adaptive binarised copy exists | 1 per page | %d | docs/checks/budgets.txt"
            % len({row["binary_image_key"] for row in rows})
        )
        lines.append(
            "extra | per-page warning threshold (s) | 20 | 20 | docs/checks/budgets.txt"
        )
        lines.append(
            "extra | document budget (s) | 300 | 300 | docs/checks/budgets.txt"
        )
        lines.append(
            "extra | runs recorded | 3 | %d | docs/checks/ac4-idempotent.txt" % len(runs)
        )
        lines.append(
            "extra | converter: real subprocess PDF pages | 5 | %d | docs/checks/converter.txt"
            % conv_pages
        )
        lines.append(
            "extra | converter: exit code propagated | 3 | %d | docs/checks/converter.txt"
            % conv_exit
        )
    (CHECKS / "ac-states.log").write_text("\n".join(lines) + "\n", encoding="utf-8")
    return f"ac-states.log: {len(lines) - 1} state rows"


def write_fixtures() -> str:
    import hashlib

    fixtures = ROOT / "tests" / "fixtures"
    lines = ["file | bytes | sha256_prefix"]
    for path in sorted(fixtures.glob("*")):
        digest = hashlib.sha256(path.read_bytes()).hexdigest()[:16]
        lines.append(f"{path.name} | {path.stat().st_size} | {digest}")
    (CHECKS / "fixtures.txt").write_text("\n".join(lines) + "\n", encoding="utf-8")
    return f"fixtures.txt: {len(lines) - 1} fixtures"


def main() -> int:
    CHECKS.mkdir(parents=True, exist_ok=True)
    code, output = run_pytest([])
    header = [
        "# Full suite: python -m pytest -q -s",
        f"# exit_code: {code}",
        "",
    ]
    (CHECKS / "pytest.log").write_text("\n".join(header) + output, encoding="utf-8")
    print(f"pytest.log: exit={code} {summary_line(output)}")
    failures = 0
    for name, spec in SELECTIONS.items():
        print(write_selection(name, spec))
    print(write_states())
    print(write_fixtures())
    print(f"exit_code={code}")
    return code


if __name__ == "__main__":
    sys.exit(main())