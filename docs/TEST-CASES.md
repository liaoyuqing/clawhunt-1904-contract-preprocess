
## 8. 测试清单

| 用例 | 覆盖 |
|---|---|
| `TestAC1FivePageDocx::test_five_page_docx_yields_five_records_and_five_pngs` | AC1 主体：5 行 + 5 张 PNG + 页号 + 200 DPI 尺寸 + 文本层 |
| `TestAC1FivePageDocx::test_five_single_page_contracts_aggregate_to_five_pages` | AC1：5 份单页合同 1/1/1/1/1 聚合 |
| `TestAC1FivePageDocx::test_source_sha256_matches_the_input_file` | AC1：每条记录的源哈希与输入字节一致 |
| `TestAC1FivePageDocx::test_page_pngs_are_visually_distinct` | AC1：5 页互不相同，排除复制同一页 |
| `TestAC1FivePageDocx::test_negative_control_double_pages_fails_the_count` | AC1 反向对照：切成 10 段则断言必红 |
| `TestAC2Skew::test_fixture_is_really_skewed_by_three_degrees` | AC2 前提：样例确实是 3.000° |
| `TestAC2Skew::test_three_degree_scan_residual_below_half_degree` | AC2：残差 < 0.5°（两条独立口径） |
| `TestAC2Skew::test_dense_text_page_survives_several_small_angles` | AC2 主力：文字密集页在 -5/-3/-1.5/1.5/3/5 六个角度下残差均 <0.5（实测最差 0.000，投影口径 0.050） |
| `TestAC2Skew::test_clean_page_is_not_rotated` | AC2 边界：0° 页不误转 |
| `TestAC2Skew::test_one_degree_skew_is_detected_and_corrected` | AC2 边界：1° 可检出并纠正 |
| `TestAC2Skew::test_extreme_skew_is_flagged_not_hard_rotated` | AC2 边界：≥10° 只标记不硬转 |
| `TestAC2Skew::test_threshold_boundary_is_exclusive` | AC2 边界：0.2° 不动，阈值排他 |
| `TestAC3QuarterTurn::test_rotated_scan_records_rotated_deg_90` | AC3：rotated_deg=90 且与原页像素差 1.48 |
| `TestAC3QuarterTurn::test_both_turn_directions_read_as_ninety` | AC3：顺/逆 90 都记 90，方向分列 |
| `TestAC3QuarterTurn::test_upside_down_page_is_recorded_as_180` | AC3 边界：180° 单独识别 |
| `TestAC3QuarterTurn::test_arbitrary_angle_is_not_mistaken_for_a_quarter_turn` | AC3 边界：45° 不当成 90 |
| `TestAC3QuarterTurn::test_negative_control_without_correction_misses_the_match` | AC3 反向对照：关掉校正即失配 |
| `TestAC4Idempotency::test_three_runs_keep_five_rows_and_no_duplicates` | AC4：三次运行恒 5 行、重复 0 |
| `TestAC4Idempotency::test_repeat_run_keeps_the_same_images` | AC4：图像字节与行 id 稳定 |
| `TestAC4Idempotency::test_second_run_updates_in_place` | AC4：更新而非重建 |
| `TestAC4Idempotency::test_negative_control_naive_insert_triples_the_rows` | AC4 反向对照：纯 insert 变 15 行 |
| `TestAC4Idempotency::test_reupload_with_fewer_pages_soft_deletes_the_extra_rows` | AC4 边界：短文档重传软删除多余页 |
| `TestBudgetsAndSources::test_document_over_budget_raises_preprocess_timeout` | 预算：超 300 s 抛 preprocess_timeout 且不写页 |
| `TestBudgetsAndSources::test_slow_page_records_a_warning` | 预算：单页超 20 s 记 warning |
| `TestBudgetsAndSources::test_png_source_is_a_single_page_document` | 输入形态：PNG 单页 |
| `TestBudgetsAndSources::test_jpg_source_is_a_single_page_document` | 输入形态：JPG 单页 |
| `TestBudgetsAndSources::test_unsupported_source_type_is_rejected` | 输入形态：不支持的类型报 unsupported_source |
| `TestBudgetsAndSources::test_binarised_copy_exists_and_differs_from_the_preview` | 二值化副本存在且仅 0/255 |
| `tests/test_converter.py::test_converter_builds_a_soffice_compatible_argv` | 生产类 argv 与 soffice 命令行一致 |
| `tests/test_converter.py::test_real_converter_run_produces_five_renderable_pages` | 生产类真跑子进程 → 5 页 PDF → 5 页图 |
| `tests/test_converter.py::test_converter_propagates_a_non_zero_exit` | 生产类退出码传播为 convert_failed |
| `tests/test_converter.py::test_converter_reports_a_timeout` | 生产类超时处理 |
| `tests/test_converter.py::test_converter_without_a_binary_fails_before_starting` | 缺二进制时前置报错 |
| `tests/test_converter.py::test_pipeline_with_the_real_converter_class` | 编排层驱动生产转换器得 5 页 |
| `tests/test_api.py::test_upload_docx_returns_five_pages` | HTTP 入口：multipart 上传 5 页 DOCX |
| `tests/test_api.py::test_upload_png_is_a_single_page` | HTTP 入口：PNG 单页 |
| `tests/test_api.py::test_upload_unsupported_extension_is_rejected` | HTTP 入口：415 |
| `tests/test_api.py::test_health_reports_service_and_libreoffice_state` | 健康检查 |