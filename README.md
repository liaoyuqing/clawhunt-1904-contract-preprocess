# 合同预处理 preprocess(contract_id) —— DOCX 转 PDF、拆页与页面图片纠偏

订单 1904（S5-DOC-005）。把一份合同文件变成「每页一张 PNG + 一条 `doc_contract_page` 记录」，
并在同一步里完成方向检测（0/90/180/270）、倾斜纠偏（OpenCV `minAreaRect`，超过 0.5° 才旋转）
和自适应二值化副本生成。重复执行同一合同不会产生重复页。

测试全部离线：DOCX 转 PDF 走可注入的转换器（LibreOffice 无头或离线桩），倾斜、旋转、二值化
都在真实图像上用 OpenCV 计算，断言读的是数据库行和桶里 PNG 的像素。

## 1. 目录

```text
app/contracts/preprocess/
  convert.py       DOCX -> PDF：LibreOffice headless（本地进程，不联网）
  stub_convert.py  离线桩转换器（python-docx + reportlab 真排版，非预置 PDF）
  pages.py         PDF 逐页 200 DPI 渲染为 PNG（pypdfium2）
  orient.py        方向检测 0/90/180/270 与转正
  skew.py          minAreaRect 倾斜测量与纠偏（阈值 0.5°）
  imaging.py       Otsu 墨迹掩膜、自适应二值化副本
  storage.py       页面图对象存储（本地实现 + 与生产同构的 key 规则）
  db.py            doc_contract_page 表定义与引擎构造
  records.py       幂等 upsert、重复行统计
  pipeline.py      preprocess(contract_id) 编排、耗时预算
  errors.py        领域异常与 error_code
app/api.py         FastAPI 路由（multipart 上传 -> 预处理 -> JSON）
migrations/        Alembic 初始迁移（含唯一约束）
tests/             41 个用例覆盖 4 条 AC 与边界
docs/checks/       实测日志（pytest 输出与机器可读状态表）
tools/             样例与证据的生成脚本
Dockerfile         LibreOffice + 开源中文字体 + OpenCV 运行时
```

## 2. 运行

```bash
python -m pip install -r requirements.txt   # 必须先装依赖
python tools/check_env.py                   # 自检：解释器、LibreOffice、缺失模块
python -m pytest -q                 # 全套，应输出 41 passed
python -m pytest -q -k AC1          # 单条验收标准
uvicorn app.api:app --port 8000     # HTTP 入口
```

HTTP 入口：`POST /contracts/{contract_id}/preprocess`，multipart 字段名 `file`，支持
`.docx` / `.pdf` / `.jpg` / `.jpeg` / `.png`。`GET /health` 返回服务状态与本地 LibreOffice 是否可用。

数据库：`DATABASE_URL` 只从环境变量读取，示例 `postgresql+psycopg://user:pass@db:5432/doc_portal`；
缺省用内存 SQLite，便于本地自测。生产用 `alembic upgrade head` 建表。

## 3. 逐条验收标准怎么复算

| AC | 断言 | 命令 | 证据 |
|---|---|---|---|
| 1 | 5 页 DOCX → 5 条 page + 5 张 PNG | `python -m pytest -q -k AC1` | `docs/checks/ac1-pages.txt` |
| — | 真 LibreOfficeConverter 子进程链路 | `python -m pytest -q tests/test_converter.py` | `docs/checks/converter.txt` |
| 2 | 倾斜 3° → 残余 < 0.5° | `python -m pytest -q -k AC2` | `docs/checks/ac2-skew.txt` |
| 3 | 旋转 90° → `rotated_deg=90` | `python -m pytest -q -k AC3` | `docs/checks/ac3-rotation.txt` |
| 4 | 重复 preprocess 页数不变 | `python -m pytest -q -k AC4` | `docs/checks/ac4-idempotent.txt` |
| — | 转换器子进程链路 | `python -m pytest -q tests/test_converter.py` | `docs/checks/converter.txt` |

`docs/checks/ac-states.log` 是同一批事实的机器可读版本（AC、状态项、期望值、实测值、证据文件），
`docs/checks/pytest.log` 是整套的原始输出。所有日志由 `python tools/make_evidence.py` 现算重写，
不含手写数字。

## 4. 样例文件

`tests/fixtures/` 全部虚构，无真实企业名与个人信息：

| 文件 | 说明 |
|---|---|
| `contract_5page.docx` | 5 页虚构合同，页间用显式分页符 |
| `contract_01..05.docx` | 5 份单页虚构合同（聚合验证 1/1/1/1/1） |
| `scan_skew_3deg.png` | 真实旋转 3.0° + 高斯噪声的扫描页 |
| `scan_rotated_90deg.png` | 顺时针 90° 的扫描页 |
| `scan_clean.png` | 干净直立页（不得被误转） |

重算：`python tools/make_fixtures.py --check`（不改变任何字节则输出 `FIXTURES_STABLE`）。

## 5. 对接点与 mock 边界

- **DOCX → PDF**：`DocxConverter` 协议的 `to_pdf(source, workdir) -> Path`。生产实现
  `LibreOfficeConverter` 调本地 `soffice --headless --convert-to pdf:writer_pdf_Export --outdir ...`，
  `SOFFICE_BIN` 可指定路径，也接受 argv 前缀（便于用 `python tests/fixtures/fake_soffice.py` 顶替二进制）。
  `tests/test_converter.py` 用这个 CLI 兼容替身**真实跑**生产类：argv 构造、子进程启动、退出码、
  超时与产物发现都是真执行，`docs/checks/converter.txt` 是其输出。装好 LibreOffice 只需换二进制，
  这个类一行不改。
- **纯离线桩**：`StubDocxConverter` 读 DOCX 的段落与分页符用 reportlab 真排版出 PDF，供不装
  LibreOffice 的机器跑完整流水线；页数、分页与文本层都是真的。
- **对象存储**：`ObjectStore` 协议的 `put(key, bytes)` / `get(key)`。仓库内是本地文件实现，
  key 形如 `contracts/{contract_id}/page-001.png`，替换成对象存储不需要改记录写入。
- **数据库**：`doc_contract_page` 的 DDL 与 Alembic 迁移都在仓库内；单测用内存 SQLite，
  线上换 PostgreSQL 16 只改 `DATABASE_URL`。
- **OCR**：本单不含 OCR，只产出二值化副本 `*-bin.png` 供后续工单使用。

## 6. 关键实现口径

- **200 DPI**：`pypdfium2` 的 `render(scale=dpi/72)`，A4 页输出约 1654×2339 像素。
- **倾斜**：Otsu 墨迹掩膜取全部前景点，`cv2.minAreaRect` 角度折到 (-45, 45]；绝对值 ≤ 0.5° 不旋转，
  ≥ 10° 视为疑似横置只记录不硬转。`skew_detected_deg` 与 `skew_applied_deg` 分开存。
  符号约定：两列都是「纠偏角」（把页面转回水平所需的旋转），与输入倾斜量大小相同、方向相反。
  正文第 3 节第 2 条给出六个角度（-5/-3/-1.5/1.5/3/5）的实测残差，最差 0.000°，独立投影口径最差 0.050°。
- **方向**：对 0/90/180/270 四个候选打分（行投影空白比 - 列投影空白比，加上左/右页边距离散度差），
  取最高分。`rotated_deg` 记 0/90/180；`rotation_direction` 另记源页被转的方向（`cw` / `ccw` / `flipped` / `none`），与施加的纠正是因为互为反向。
- **幂等**：按 `(contract_id, page_no)` 唯一键；重复执行只更新，不插入。重新上传更短的文档时，
  多出来的页置 `deleted_at` 软删除，活跃行数等于页数。
- **预算**：单页超过 20 s 记一条 warning 但仍入库；整份超过 300 s 抛 `PreprocessTimeout`，
  `error_code=preprocess_timeout`，且不写任何页记录。
- **中文字体**：Dockerfile 装 `fonts-noto-cjk`（OFL-1.1 开源）并配 fontconfig 别名，
  DOCX 里写 SimHei / SimSun / Microsoft YaHei 时也能落到 Noto CJK，不缺字。

## 7. 已知边界

- 方向检测基于版面统计，不是深度学习 OCR 方向分类器；整页纯图无文字的页面会回落到 0° 并只做倾斜校正。
- 倾斜检测假设页面主体是横排文字块；表格特别稀疏的页面可能偏 0.1° 量级，仍在 0.5° 阈值内。
- 报告里的 `pgvector`、`Redis` 等全平台依赖不在本单范围，本单只落 `doc_contract_page`。