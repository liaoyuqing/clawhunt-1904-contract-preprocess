# Contract preprocessing service (order 1904).
#
# The image carries LibreOffice in headless mode (DOCX -> PDF happens locally,
# never through an online conversion service) and an open-source CJK font so a
# converted DOCX never renders with missing glyphs.
FROM python:3.11-slim-bookworm

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    DEBIAN_FRONTEND=noninteractive \
    SOFFICE_BIN=/usr/bin/soffice \
    DATABASE_URL="postgresql+psycopg://doc:doc@db:5432/doc_portal" \
    CONTRACT_UPLOAD_ROOT=/var/lib/contracts/uploads \
    PAGE_IMAGE_ROOT=/var/lib/contracts/page-images

# LibreOffice headless + open-source CJK fonts (Noto Sans CJK: OFL-1.1) +
# libgl/cairo runtime that soffice links against, and the OpenCV shared libs.
RUN apt-get update \
 && apt-get install -y --no-install-recommends \
      libreoffice-writer \
      libreoffice-core \
      fonts-noto-cjk \
      fonts-noto-cjk-extra \
      libgl1 \
      libglib2.0-0 \
      libgomp1 \
 && rm -rf /var/lib/apt/lists/*

# Make the Noto CJK family the default for CJK runs and give LibreOffice a
# fontconfig alias so a DOCX that asks for a Windows font still finds glyphs.
RUN fc-cache -f \
 && printf "%s\n" \
      "<?xml version=\"1.0\"?>" \
      "<!DOCTYPE fontconfig SYSTEM \"fonts.dtd\">" \
      "<fontconfig>" \
      "  <alias binding=\"same\"><family>SimHei</family><prefer><family>Noto Sans CJK SC</family></prefer></alias>" \
      "  <alias binding=\"same\"><family>SimSun</family><prefer><family>Noto Serif CJK SC</family></prefer></alias>" \
      "  <alias binding=\"same\"><family>Microsoft YaHei</family><prefer><family>Noto Sans CJK SC</family></prefer></alias>" \
      "</fontconfig>" \
      > /etc/fonts/conf.d/99-cjk-alias.conf \
 && fc-cache -f

WORKDIR /srv/app

COPY requirements.txt ./requirements.txt
RUN pip install --no-cache-dir -r requirements.txt

COPY app ./app
COPY migrations ./migrations
COPY alembic.ini ./alembic.ini

RUN mkdir -p /var/lib/contracts/uploads /var/lib/contracts/page-images \
 && test -x "$SOFFICE_BIN" \
 && soffice --headless --version

EXPOSE 8000
HEALTHCHECK --interval=30s --timeout=5s --start-period=20s \
  CMD ["python", "-c", "import urllib.request; urllib.request.urlopen('http://localhost:8000/health', timeout=3)"]

CMD ["uvicorn", "app.api:app", "--host", "0.0.0.0", "--port", "8000"]