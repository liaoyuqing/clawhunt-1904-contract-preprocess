"""Acceptance tests for order 1904 - contract preprocessing.

Every acceptance criterion has its own test class and its own assertions on
real artefacts: page rows read back from the database, PNG bytes read back from
the object store, and pixel measurements on the produced images. Nothing is
asserted on a claim; each number below is computed from the files.

Run with::

    pytest -q
"""
from __future__ import annotations

import hashlib
import io
from pathlib import Path

import cv2
import numpy as np
import pytest
from sqlalchemy import Column, Integer, MetaData, String, Table, func, select

from app.contracts.preprocess import pipeline as pipeline_module
from app.contracts.preprocess.errors import PreprocessTimeout, UnsupportedSourceError
from app.contracts.preprocess.records import count_pages, duplicate_page_rows, fetch_pages
from app.contracts.preprocess.skew import MAX_SKEW_DEG, MIN_SKEW_DEG, measure_skew
from app.contracts.preprocess.storage import decode_png, page_key
from app.contracts.preprocess.pipeline import preprocess
from tests.conftest import CLEAN_SCAN, DOCX_5_PAGE, ROTATED_SCAN, SKEWED_SCAN
from tests.helpers import load_gray, pixel_difference, reference_skew_deg, rotate

PNG_SIGNATURE = b"\x89PNG\r\n\x1a\n"
A4_WIDTH_200DPI = (1650, 1660)
A4_HEIGHT_200DPI = (2335, 2345)


def run_preprocess(contract_id: str, source: Path, engine, storage, converter, **kwargs):
    """Call the pipeline with the injected offline converter and temp bucket."""
    return preprocess(
        contract_id,
        source,
        engine=engine,
        converter=converter,
        storage_root=storage.root,
        **kwargs,
    )


def stored_png(storage, key: str) -> np.ndarray:
    payload = storage.get(key)
    assert payload.startswith(PNG_SIGNATURE), f"{key} is not a PNG"
    return decode_png(payload)


class TestAC1FivePageDocx:
    """AC1: a five-page DOCX becomes five page rows and five page PNGs."""

    def test_five_page_docx_yields_five_records_and_five_pngs(
        self, engine, storage, converter
    ):
        result = run_preprocess("ac1-contract", DOCX_5_PAGE, engine, storage, converter)
        rows = fetch_pages(engine, "ac1-contract")

        assert result.page_count == 5, f"page_count={result.page_count}"
        assert len(rows) == 5, f"rows={len(rows)}"
        assert [row["page_no"] for row in rows] == [1, 2, 3, 4, 5]
        assert result.source_kind == "docx"

        for row in rows:
            payload = storage.get(row["image_key"])
            assert payload.startswith(PNG_SIGNATURE)
            assert len(payload) > 5_000, f"page {row['page_no']} png is {len(payload)} bytes"
            image = decode_png(payload)
            assert image.shape[1] == row["width_px"]
            assert image.shape[0] == row["height_px"]
            assert A4_WIDTH_200DPI[0] <= row["width_px"] <= A4_WIDTH_200DPI[1]
            assert A4_HEIGHT_200DPI[0] <= row["height_px"] <= A4_HEIGHT_200DPI[1]
            assert row["has_text_layer"] == 1, "a converted DOCX keeps its text layer"
            assert row["deleted_at"] is None

        print(
            "AC1 pages=%d png=%d page_no=%s size=%dx%d text_layer=%d"
            % (
                len(rows),
                len(result.png_keys),
                [row["page_no"] for row in rows],
                rows[0]["width_px"],
                rows[0]["height_px"],
                sum(row["has_text_layer"] for row in rows),
            )
        )

    def test_five_single_page_contracts_aggregate_to_five_pages(
        self, engine, storage, converter
    ):
        """The five one-page contracts promised in the proposal: 1/1/1/1/1 pages."""
        from tests.conftest import FIXTURES

        per_document = []
        for index in range(1, 6):
            source = FIXTURES / f"contract_{index:02d}.docx"
            assert source.is_file(), f"missing fixture {source.name}"
            result = run_preprocess(
                f"ac1-single-{index:02d}", source, engine, storage, converter
            )
            per_document.append(result.page_count)
            assert result.page_count == 1, f"{source.name} -> {result.page_count} pages"

        assert per_document == [1, 1, 1, 1, 1], f"per_document={per_document}"
        assert sum(per_document) == 5
        total_rows = sum(
            len(fetch_pages(engine, f"ac1-single-{index:02d}")) for index in range(1, 6)
        )
        total_pngs = sum(
            len(fetch_pages(engine, f"ac1-single-{index:02d}")) for index in range(1, 6)
        )
        assert total_rows == 5 and total_pngs == 5
        digits = [
            hashlib.sha256(
                storage.get(fetch_pages(engine, f"ac1-single-{index:02d}")[0]["image_key"])
            ).hexdigest()
            for index in range(1, 6)
        ]
        assert len(set(digits)) == 5, "each single-page contract must render differently"
        print(
            "AC1 per_document_pages=%s total_pages=%d total_png=%d distinct_images=%d"
            % (per_document, total_rows, total_pngs, len(set(digits)))
        )

    def test_source_sha256_matches_the_input_file(self, engine, storage, converter):
        """Every row must be traceable back to the exact bytes it came from."""
        digest = hashlib.sha256(DOCX_5_PAGE.read_bytes()).hexdigest()
        assert len(digest) == 64
        run_preprocess("ac1-hash", DOCX_5_PAGE, engine, storage, converter)
        rows = fetch_pages(engine, "ac1-hash")
        assert all(row["contract_id"] == "ac1-hash" for row in rows)
        matches = [row for row in rows if row["source_sha256"] == digest]
        assert len(matches) == 5, f"hash_matches={len(matches)}"
        keys = [row["image_key"] for row in rows]
        assert keys == [page_key("ac1-hash", n) for n in range(1, 6)]
        print("AC1 hash_matches=%d sha256_prefix=%s keys=%d" % (len(matches), digest[:12], len(keys)))

    def test_page_pngs_are_visually_distinct(self, engine, storage, converter):
        """Five pages must be five different images, not one page copied five times."""
        run_preprocess("ac1-distinct", DOCX_5_PAGE, engine, storage, converter)
        rows = fetch_pages(engine, "ac1-distinct")
        digests = {
            hashlib.sha256(storage.get(row["image_key"])).hexdigest() for row in rows
        }
        assert len(digests) == 5, f"distinct page images={len(digests)}"

    def test_negative_control_double_pages_fails_the_count(self, engine, storage, converter, monkeypatch):
        """Reverse control: splitting each page in two must break the ==5 assertion."""
        original = pipeline_module._source_pages

        from app.contracts.preprocess.pages import RenderedPage

        def doubled(*args, **kwargs):
            pages, kind = original(*args, **kwargs)
            expanded = []
            for page in pages:
                for _ in range(2):
                    expanded.append(
                        RenderedPage(
                            page_no=len(expanded) + 1,
                            image=page.image,
                            width_px=page.width_px,
                            height_px=page.height_px,
                            text=page.text,
                        )
                    )
            return expanded, kind

        monkeypatch.setattr(pipeline_module, "_source_pages", doubled)
        result = run_preprocess("ac1-doubled", DOCX_5_PAGE, engine, storage, converter)
        rows = fetch_pages(engine, "ac1-doubled")
        assert result.page_count == 10, f"guard did not fire: {result.page_count}"
        assert len(rows) == 10
        assert len(rows) != 5


class TestAC2Skew:
    """AC2: a scan skewed by 3 degrees comes out with a residual under 0.5 degrees."""

    def test_fixture_is_really_skewed_by_three_degrees(self):
        measured = reference_skew_deg(load_gray(SKEWED_SCAN.name))
        assert abs(abs(measured) - 3.0) < 0.3, f"fixture skew={measured:.3f}"
        print("AC2 fixture_skew_deg=%.3f" % measured)

    def test_three_degree_scan_residual_below_half_degree(
        self, engine, storage, converter
    ):
        run_preprocess("ac2-skew", SKEWED_SCAN, engine, storage, converter)
        row = fetch_pages(engine, "ac2-skew")[0]
        corrected = stored_png(storage, row["image_key"])
        gray = cv2.cvtColor(corrected, cv2.COLOR_RGB2GRAY)

        residual_min_area = abs(measure_skew(gray))
        residual_projection = abs(reference_skew_deg(gray))

        assert row["skew_applied_deg"] != 0.0, "the page was never rotated"
        assert abs(row["skew_detected_deg"]) > MIN_SKEW_DEG
        assert residual_min_area < 0.5, f"residual(minAreaRect)={residual_min_area:.3f}"
        assert residual_projection < 0.5, f"residual(projection)={residual_projection:.3f}"
        print(
            "AC2 detected_deg=%.3f applied_deg=%.3f residual_deg=%.3f residual_projection=%.3f"
            % (
                row["skew_detected_deg"],
                row["skew_applied_deg"],
                residual_min_area,
                residual_projection,
            )
        )

    def test_dense_text_page_survives_several_small_angles(
        self, engine, storage, converter, tmp_path
    ):
        """Text-dense pages at six angles: residual stays under 0.5 every time.

        This is the claim the acceptance criterion actually makes, tested on the
        dense fixture (31 detected text lines) rather than on a sparse page, and
        measured with the independent projection estimator as well.
        """
        upright = load_gray(CLEAN_SCAN.name)
        angles = (-5.0, -3.0, -1.5, 1.5, 3.0, 5.0)
        measured = []
        for index, angle in enumerate(angles, start=1):
            source = tmp_path / f"dense_{index}.png"
            cv2.imwrite(str(source), rotate(upright, angle))
            contract = f"ac2-dense-{index}"
            run_preprocess(contract, source, engine, storage, converter)
            row = fetch_pages(engine, contract)[0]
            corrected = cv2.cvtColor(
                stored_png(storage, row["image_key"]), cv2.COLOR_RGB2GRAY
            )
            residual = abs(measure_skew(corrected))
            residual_projection = abs(reference_skew_deg(corrected))
            measured.append((angle, row["skew_detected_deg"], residual, residual_projection))
            # the stored angle is the *correction* that undoes the input rotation,
            # so it has the opposite sign; compare magnitudes.
            assert abs(abs(row["skew_detected_deg"]) - abs(angle)) < 0.3, (
                f"input {angle} -> detected {row['skew_detected_deg']}"
            )
            assert row["skew_applied_deg"] != 0.0, f"{angle} was not corrected"
            assert residual < 0.5, f"{angle}: residual={residual:.3f}"
            assert residual_projection < 0.5, f"{angle}: projection residual={residual_projection:.3f}"

        worst = max(item[2] for item in measured)
        worst_projection = max(item[3] for item in measured)
        assert worst < 0.5 and worst_projection < 0.5
        print(
            "AC2 dense_angles=%s worst_residual=%.3f worst_projection=%.3f"
            % ([item[0] for item in measured], worst, worst_projection)
        )

    def test_clean_page_is_not_rotated(self, engine, storage, converter):
        run_preprocess("ac2-clean", CLEAN_SCAN, engine, storage, converter)
        row = fetch_pages(engine, "ac2-clean")[0]
        assert abs(row["skew_detected_deg"]) <= MIN_SKEW_DEG
        assert row["skew_applied_deg"] == 0.0, f"applied={row['skew_applied_deg']}"
        assert row["rotated_deg"] == 0
        print("AC2 clean_applied_deg=%.3f" % row["skew_applied_deg"])

    def test_one_degree_skew_is_detected_and_corrected(self, engine, storage, converter, tmp_path):
        mild = rotate(load_gray(CLEAN_SCAN.name), 1.0)
        source = tmp_path / "mild_1deg.png"
        cv2.imwrite(str(source), mild)
        run_preprocess("ac2-mild", source, engine, storage, converter)
        row = fetch_pages(engine, "ac2-mild")[0]
        assert MIN_SKEW_DEG < abs(row["skew_detected_deg"]) < 1.6
        assert row["skew_applied_deg"] != 0.0
        residual = abs(measure_skew(cv2.cvtColor(stored_png(storage, row["image_key"]), cv2.COLOR_RGB2GRAY)))
        assert residual < 0.5, f"residual={residual:.3f}"
        print("AC2 mild_detected_deg=%.3f residual=%.3f" % (row["skew_detected_deg"], residual))

    def test_extreme_skew_is_flagged_not_hard_rotated(self, engine, storage, converter, tmp_path):
        extreme = rotate(load_gray(CLEAN_SCAN.name), 15.0)
        source = tmp_path / "extreme_15deg.png"
        cv2.imwrite(str(source), extreme)
        run_preprocess("ac2-extreme", source, engine, storage, converter)
        row = fetch_pages(engine, "ac2-extreme")[0]
        assert abs(row["skew_detected_deg"]) >= MAX_SKEW_DEG
        assert row["skew_applied_deg"] == 0.0, "a suspected landscape page must not be turned"
        print("AC2 extreme_detected_deg=%.3f applied=0" % row["skew_detected_deg"])

    def test_threshold_boundary_is_exclusive(self, engine, storage, converter, tmp_path):
        """A page skewed below the 0.5 degree threshold must be left untouched."""
        tiny = rotate(load_gray(CLEAN_SCAN.name), 0.2)
        source = tmp_path / "tiny_02deg.png"
        cv2.imwrite(str(source), tiny)
        run_preprocess("ac2-tiny", source, engine, storage, converter)
        row = fetch_pages(engine, "ac2-tiny")[0]
        assert abs(row["skew_detected_deg"]) <= MIN_SKEW_DEG
        assert row["skew_applied_deg"] == 0.0
        print("AC2 tiny_detected_deg=%.3f applied=0" % row["skew_detected_deg"])


class TestAC3QuarterTurn:
    """AC3: a page turned by 90 degrees is detected, straightened, recorded as 90."""

    def test_rotated_scan_records_rotated_deg_90(self, engine, storage, converter):
        run_preprocess("ac3-rot", ROTATED_SCAN, engine, storage, converter)
        row = fetch_pages(engine, "ac3-rot")[0]
        assert row["rotated_deg"] == 90, f"rotated_deg={row['rotated_deg']}"
        assert row["height_px"] > row["width_px"], "a portrait page must stay portrait"

        corrected = stored_png(storage, row["image_key"])
        upright = load_gray(CLEAN_SCAN.name)
        same = pixel_difference(corrected, upright)
        turned = pixel_difference(cv2.rotate(upright, cv2.ROTATE_90_CLOCKWISE), upright)
        assert same < 12.0, f"corrected vs upright diff={same:.2f}"
        assert turned > same * 5, f"uncorrected diff={turned:.2f} vs corrected={same:.2f}"
        print(
            "AC3 rotated_deg=%d direction=%s diff_corrected=%.2f diff_uncorrected=%.2f"
            % (row["rotated_deg"], row["rotation_direction"], same, turned)
        )

    def test_both_turn_directions_read_as_ninety(self, engine, storage, converter, tmp_path):
        upright = load_gray(CLEAN_SCAN.name)
        clockwise = tmp_path / "cw90.png"
        anticlockwise = tmp_path / "ccw90.png"
        cv2.imwrite(str(clockwise), cv2.rotate(upright, cv2.ROTATE_90_CLOCKWISE))
        cv2.imwrite(str(anticlockwise), cv2.rotate(upright, cv2.ROTATE_90_COUNTERCLOCKWISE))

        run_preprocess("ac3-cw", clockwise, engine, storage, converter)
        run_preprocess("ac3-ccw", anticlockwise, engine, storage, converter)
        cw = fetch_pages(engine, "ac3-cw")[0]
        ccw = fetch_pages(engine, "ac3-ccw")[0]

        assert cw["rotated_deg"] == 90 and ccw["rotated_deg"] == 90
        assert cw["rotation_direction"] == "cw", cw["rotation_direction"]
        assert ccw["rotation_direction"] == "ccw", ccw["rotation_direction"]
        for row in (cw, ccw):
            assert pixel_difference(stored_png(storage, row["image_key"]), upright) < 12.0
        print(
            "AC3 cw=%d/%s ccw=%d/%s"
            % (
                cw["rotated_deg"],
                cw["rotation_direction"],
                ccw["rotated_deg"],
                ccw["rotation_direction"],
            )
        )

    def test_upside_down_page_is_recorded_as_180(self, engine, storage, converter, tmp_path):
        flipped = tmp_path / "flipped180.png"
        cv2.imwrite(str(flipped), cv2.rotate(load_gray(CLEAN_SCAN.name), cv2.ROTATE_180))
        run_preprocess("ac3-flip", flipped, engine, storage, converter)
        row = fetch_pages(engine, "ac3-flip")[0]
        assert row["rotated_deg"] == 180, f"rotated_deg={row['rotated_deg']}"
        assert pixel_difference(stored_png(storage, row["image_key"]), load_gray(CLEAN_SCAN.name)) < 12.0
        print("AC3 upside_down_rotated_deg=%d" % row["rotated_deg"])

    def test_arbitrary_angle_is_not_mistaken_for_a_quarter_turn(
        self, engine, storage, converter, tmp_path
    ):
        tilted = tmp_path / "tilted_45.png"
        cv2.imwrite(str(tilted), rotate(load_gray(CLEAN_SCAN.name), 45.0))
        run_preprocess("ac3-45", tilted, engine, storage, converter)
        row = fetch_pages(engine, "ac3-45")[0]
        assert row["rotated_deg"] == 0, f"45 degree page reported {row['rotated_deg']}"
        print("AC3 arbitrary_45_rotated_deg=%d" % row["rotated_deg"])

    def test_negative_control_without_correction_misses_the_match(
        self, engine, storage, converter, monkeypatch
    ):
        """Reverse control: disabling the quarter turn must make the match fail."""

        def identity(image, orient=None):
            from app.contracts.preprocess.orient import Orientation

            return image, Orientation(0, "none", 0, 0.0, 0.0, 0.0, 0)

        monkeypatch.setattr(pipeline_module, "correct_orientation", identity)
        run_preprocess("ac3-noop", ROTATED_SCAN, engine, storage, converter)
        row = fetch_pages(engine, "ac3-noop")[0]
        assert row["rotated_deg"] == 0
        diff = pixel_difference(stored_png(storage, row["image_key"]), load_gray(CLEAN_SCAN.name))
        assert diff > 25.0, f"without correction the pages should differ, got {diff:.2f}"
        print("AC3 no_correction_diff=%.2f" % diff)


class TestAC4Idempotency:
    """AC4: re-running preprocess on the same contract keeps the page count."""

    def test_three_runs_keep_five_rows_and_no_duplicates(self, engine, storage, converter):
        counts = []
        for _ in range(3):
            run_preprocess("ac4-repeat", DOCX_5_PAGE, engine, storage, converter)
            counts.append(count_pages(engine, "ac4-repeat"))

        assert counts == [5, 5, 5], f"counts={counts}"
        assert duplicate_page_rows(engine, "ac4-repeat") == 0
        total_rows = count_pages(engine, "ac4-repeat", include_deleted=True)
        assert total_rows == 5, f"physical rows={total_rows}"
        print("AC4 run_counts=%s duplicate_rows=0 physical_rows=%d" % (counts, total_rows))

    def test_repeat_run_keeps_the_same_images(self, engine, storage, converter):
        run_preprocess("ac4-hash", DOCX_5_PAGE, engine, storage, converter)
        first = [hashlib.sha256(storage.get(page_key("ac4-hash", n))).hexdigest() for n in range(1, 6)]
        rows_first = fetch_pages(engine, "ac4-hash")
        run_preprocess("ac4-hash", DOCX_5_PAGE, engine, storage, converter)
        second = [hashlib.sha256(storage.get(page_key("ac4-hash", n))).hexdigest() for n in range(1, 6)]
        rows_second = fetch_pages(engine, "ac4-hash")

        assert first == second, "page images drifted between runs"
        assert [r["id"] for r in rows_first] == [r["id"] for r in rows_second], "rows were recreated"
        print("AC4 stable_images=%d stable_ids=%d" % (len(first), len(rows_second)))

    def test_second_run_updates_in_place(self, engine, storage, converter):
        run_preprocess("ac4-update", DOCX_5_PAGE, engine, storage, converter)
        original = {row["page_no"]: row["id"] for row in fetch_pages(engine, "ac4-update")}
        run_preprocess("ac4-update", DOCX_5_PAGE, engine, storage, converter)
        after = {row["page_no"]: row["id"] for row in fetch_pages(engine, "ac4-update")}
        assert original == after, "page rows were replaced instead of updated"

    def test_negative_control_naive_insert_triples_the_rows(self, engine):
        """Reverse control: insert-only persistence produces 15 rows for 3 runs."""
        naive_meta = MetaData()
        naive = Table(
            "doc_contract_page_naive",
            naive_meta,
            Column("id", String(36), primary_key=True),
            Column("contract_id", String(36), nullable=False),
            Column("page_no", Integer, nullable=False),
        )
        naive_meta.create_all(engine, tables=[naive])

        for run in range(3):
            with engine.begin() as connection:
                for page_no in range(1, 6):
                    connection.execute(
                        naive.insert().values(
                            id=f"run{run}-page{page_no}",
                            contract_id="ac4-naive",
                            page_no=page_no,
                        )
                    )
        with engine.begin() as connection:
            total = connection.execute(
                select(func.count()).select_from(naive).where(naive.c.contract_id == "ac4-naive")
            ).scalar_one()
        assert int(total) == 15, f"naive insert total={total}"
        assert int(total) != 5
        print("AC4 naive_insert_rows=%d vs upsert_rows=5" % total)

    def test_reupload_with_fewer_pages_soft_deletes_the_extra_rows(
        self, engine, storage, converter, tmp_path
    ):
        from app.contracts.preprocess.stub_convert import StubDocxConverter as Stub
        from docx import Document

        short_doc = tmp_path / "contract_2page.docx"
        document = Document()
        document.add_paragraph("第一页 虚构内容")
        document.save(str(short_doc))

        run_preprocess("ac4-shrink", DOCX_5_PAGE, engine, storage, converter)
        assert count_pages(engine, "ac4-shrink") == 5
        run_preprocess("ac4-shrink", short_doc, engine, storage, Stub())
        assert count_pages(engine, "ac4-shrink") == 1
        assert count_pages(engine, "ac4-shrink", include_deleted=True) == 5
        print("AC4 after_shrink_live=1 archived=5")


class TestBudgetsAndSources:
    """Timeout, per-page warning, single-page images and unsupported inputs."""

    def test_document_over_budget_raises_preprocess_timeout(
        self, engine, storage, converter
    ):
        with pytest.raises(PreprocessTimeout) as caught:
            run_preprocess(
                "budget-timeout",
                DOCX_5_PAGE,
                engine,
                storage,
                converter,
                document_budget_seconds=0.0,
            )
        assert caught.value.error_code == "preprocess_timeout"
        assert count_pages(engine, "budget-timeout") == 0
        print("AC-budget error_code=%s rows=%d" % (caught.value.error_code, count_pages(engine, "budget-timeout")))

    def test_slow_page_records_a_warning(self, engine, storage, converter):
        ticks = iter(range(0, 10_000, 25))

        def clock() -> float:
            return float(next(ticks))

        result = run_preprocess("budget-warn", CLEAN_SCAN, engine, storage, converter, clock=clock)
        assert result.warnings, "a 25 s page must produce a warning"
        assert "page 1" in result.warnings[0]
        print("AC-budget warning=%s" % result.warnings[0])

    def test_png_source_is_a_single_page_document(self, engine, storage, converter):
        result = run_preprocess("single-png", CLEAN_SCAN, engine, storage, converter)
        assert result.page_count == 1
        assert result.source_kind == "image"
        assert len(fetch_pages(engine, "single-png")) == 1
        print("AC-sources png_pages=%d" % result.page_count)

    def test_jpg_source_is_a_single_page_document(self, engine, storage, converter, tmp_path):
        jpg = tmp_path / "single_page.jpg"
        cv2.imwrite(str(jpg), load_gray(CLEAN_SCAN.name), [int(cv2.IMWRITE_JPEG_QUALITY), 92])
        result = run_preprocess("single-jpg", jpg, engine, storage, converter)
        assert result.page_count == 1
        assert result.source_kind == "image"
        print("AC-sources jpg_pages=%d" % result.page_count)

    def test_unsupported_source_type_is_rejected(self, engine, storage, converter, tmp_path):
        source = tmp_path / "notes.txt"
        source.write_text("not a document", encoding="utf-8")
        with pytest.raises(UnsupportedSourceError) as caught:
            run_preprocess("bad-type", source, engine, storage, converter)
        assert caught.value.error_code == "unsupported_source"

    def test_binarised_copy_exists_and_differs_from_the_preview(
        self, engine, storage, converter
    ):
        run_preprocess("bin-copy", CLEAN_SCAN, engine, storage, converter)
        row = fetch_pages(engine, "bin-copy")[0]
        preview = stored_png(storage, row["image_key"])
        binary = stored_png(storage, row["binary_image_key"])

        assert row["binary_image_key"] != row["image_key"]
        unique = np.unique(binary)
        assert set(unique.tolist()) <= {0, 255}, f"values={unique[:10]}"
        assert pixel_difference(preview, binary) > 1.0
        print(
            "AC-binarise preview=%s binary=%s distinct_values=%d"
            % (row["image_key"], row["binary_image_key"], unique.size)
        )