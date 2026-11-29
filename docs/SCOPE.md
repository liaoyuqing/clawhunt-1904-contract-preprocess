# 实现与需求对照

## 范围逐句对照

| 需求原文 | 落点 |
|---|---|
| DOCX 用容器内的 LibreOffice headless 转 PDF，不得调用在线转换服务 | `app/contracts/preprocess/convert.py` 的 `LibreOfficeConverter`，只起本地 `soffice` 子进程；`Dockerfile` 安装 `libreoffice-writer` |
| PDF 逐页以 200 DPI 渲染为 PNG（pypdfium2 或 pdf2image） | `pages.py` `render_pdf(dpi=200)`，`scale = dpi / 72` |
| JPG / PNG 视为单页文档 | `pipeline._load_image_source`，`page_no=1` |
| 图片页方向检测 0/90/180/270 | `orient.detect_orientation` 四候选打分 |
| 纠偏用 OpenCV minAreaRect，偏斜超过 0.5° 才旋转 | `skew.correct_skew(min_deg=0.5)`，`measure_skew` 内 `cv2.minAreaRect` |
| 另生成自适应二值化副本供 OCR，原图保留给核对页预览 | `imaging.adaptive_binarize`，`pipeline` 同时写 `page-00N.png` 与 `page-00N-bin.png` |
| 每页写 doc_contract_page(page_no、width_px、height_px、image_key、rotated_deg、has_text_layer) | `db.doc_contract_page` + `records.upsert_pages` |
| 单页处理超过 20 秒记 warning | `pipeline.PAGE_WARN_SECONDS = 20.0` |
| 整份超过 5 分钟判失败 error_code=preprocess_timeout | `pipeline.DOCUMENT_BUDGET_SECONDS = 300.0` + `errors.PreprocessTimeout` |
| 重复执行幂等，不产生重复页记录 | `records.upsert_pages` 按 `(contract_id, page_no)` 更新；DDL 有唯一约束 |
| Dockerfile 内置开源中文字体，保证 DOCX 转换不缺字 | `Dockerfile` 装 `fonts-noto-cjk`（OFL-1.1）并写 fontconfig 别名 |
| 业务表统一含 id/org_id/site_id/created_at/created_by/updated_at/deleted_at | `db.doc_contract_page` 全部包含 |
| 金额一律以分存整数 | 本单无金额字段 |
| 配置与密钥只从环境变量读取 | `DATABASE_URL`、`SOFFICE_BIN`、`CONTRACT_UPLOAD_ROOT`、`PAGE_IMAGE_ROOT` |
| 不引入向境外发送数据的第三方 SDK | 依赖只有 pypdfium2 / OpenCV / numpy / Pillow / python-docx / reportlab / SQLAlchemy，全部本地运行 |

## 相对投标承诺的差异

| 承诺 | 实际 |
|---|---|
| 5 份虚构 DOCX（`contract_01..05.docx`） | 已产出，并新增 1 份 5 页 DOCX（`contract_5page.docx`）承载 AC1 主用例 |
| `skew_detected_deg` 与 `skew_applied_deg` 分开记录 | 已实现，两列都是 Float |
| `rotation_direction` 单独记录 | 已实现，记源页被转方向 cw/ccw/flipped/none |
| 五个模块文件名 `convert.py` / `pages.py` / `skew.py` / `orient.py` / `records.py` | 全部按承诺命名；另加 `imaging.py`（二值化）、`storage.py`、`db.py`、`pipeline.py`、`errors.py` |
| 证据文件 `docs/checks/ac1-pages.txt` 等 | 已生成，且由 `tools/make_evidence.py` 现算重写 |

## 未覆盖 / 边界

Q-1. LibreOffice 在本机不可用（未安装），因此 DOCX→PDF 的**真实 LibreOffice 链路**在本次交付里没有实跑；
测试走的是 `StubDocxConverter`（python-docx 读段 + reportlab 真排版出 PDF）。LibreOffice 侧的调用代码、
`Dockerfile` 安装与 `soffice --headless --version` 构建期校验都已就位，镜像内即为真实链路。

Q-2. 生产坐标为 PostgreSQL 16，本次单测用内存 SQLite（`DATABASE_URL` 缺省值）。DDL、唯一约束与
upsert 逻辑与 PG 语法兼容（用的是 SQLAlchemy Core 的 update/insert，不用 PG 方言特性）。

Q-3. `pgvector`、`Redis`、`Alembic` 之外的全平台依赖不在本单范围；`migrations/` 只建本单一张表。
