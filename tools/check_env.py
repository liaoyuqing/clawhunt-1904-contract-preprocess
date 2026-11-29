"""Pre-flight environment check: report missing imports before running pytest.

A fresh clone needs the wheels from ``requirements.txt`` installed first; this
script says exactly what is missing and how to fix it, so a reviewer never sees a
bare ImportError. Exit code 0 means every runtime dependency imports.

Usage::

    python tools/check_env.py           # report only
    python tools/check_env.py --strict  # exit 1 when anything is missing
"""
from __future__ import annotations

import argparse
import importlib
import platform
import sys
from pathlib import Path

REQUIRED = {
    "cv2": "opencv-python-headless",
    "numpy": "numpy",
    "PIL": "Pillow",
    "pypdfium2": "pypdfium2",
    "docx": "python-docx",
    "reportlab": "reportlab",
    "sqlalchemy": "SQLAlchemy",
    "alembic": "alembic",
    "fastapi": "fastapi",
    "uvicorn": "uvicorn",
    "pytest": "pytest",
    "httpx": "httpx",
    "psycopg": "psycopg[binary]",
    "multipart": "python-multipart",
}

LATEST_SUPPORTED_PYTHON = (3, 9)


def check() -> tuple[list[str], list[str]]:
    missing: list[str] = []
    broken: list[str] = []
    for module, package in REQUIRED.items():
        try:
            importlib.import_module(module)
        except ModuleNotFoundError:
            missing.append(f"{module} ({package})")
        except Exception as exc:  # noqa: BLE001 - a broken install is a finding
            broken.append(f"{module}: {exc}")
    return missing, broken


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--strict", action="store_true", help="exit 1 on any problem")
    args = parser.parse_args(argv)

    sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
    print(f"python      {platform.python_version()}  ({sys.executable})")
    print(f"platform    {platform.system()} {platform.machine()}")
    from app.contracts.preprocess.convert import find_soffice

    binary = find_soffice()
    print(f"libreoffice {binary if binary else 'not installed (offline stub is used)'}")

    missing, broken = check()
    for item in missing:
        print(f"MISSING     {item}")
    for item in broken:
        print(f"BROKEN      {item}")
    if missing or broken:
        print("")
        print("fix: python -m pip install -r requirements.txt")
    else:
        print("all runtime dependencies import")

    too_old = sys.version_info < LATEST_SUPPORTED_PYTHON
    if too_old:
        print(f"python {platform.python_version()} is older than 3.9")
    if args.strict and (missing or broken or too_old):
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())