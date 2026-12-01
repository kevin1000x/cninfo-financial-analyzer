# CNINFO Financial Analyzer — web API image
# Default usage (HF Spaces / docker run):
#   docker build -t cninfo-analyzer .
#   docker run -p 7860:7860 \
#     -e SUPABASE_URL=... -e SUPABASE_PUBLISHABLE_KEY=... \
#     -e SUPABASE_SERVICE_ROLE_KEY=... \
#     -e FINAUDIT_API_TOKEN=... \
#     cninfo-analyzer
#
# CLI mode (override entrypoint):
#   docker run --entrypoint python cninfo-analyzer \
#     -m src.pipeline analyze --companies examples/company_list.csv \
#     --years 2020-2022 --financial-data examples/financial_data.csv

FROM python:3.12-slim

LABEL description="CNINFO Financial Report Analyzer (FastAPI web layer)"

WORKDIR /app

# System libs:
#   - gcc/g++ + zlib/jpeg/png dev headers: build wheels that ship no
#     arm64/manylinux binary for this base image
#
# The table engines and OCR fallback are opt-in (requirements-full.txt), so
# their system packages are not installed here. To serve scanned PDFs or
# camelot/tabula extraction, add them back alongside that requirements file:
#   tesseract-ocr tesseract-ocr-chi-sim   for pytesseract
#   poppler-utils                         for pdf2image
#   ghostscript libgl1 libglib2.0-0       for camelot-py[cv]
#   default-jre-headless                  for tabula-py
RUN apt-get update && apt-get install -y --no-install-recommends \
        gcc g++ \
        zlib1g-dev libjpeg-dev libpng-dev \
    && rm -rf /var/lib/apt/lists/*

# Cache layer for Python deps
COPY requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt

# App source — only what runtime needs (tests/docs/scripts excluded via .dockerignore)
COPY src/ ./src/
COPY api/ ./api/
COPY config.yaml ./
COPY examples/ ./examples/
COPY data/dictionaries/ ./data/dictionaries/

# scripts/prepare_finaudit.py exports the exact release-lock.json commit.
# A plain placeholder must never produce a seemingly healthy release image.
COPY build/finaudit/ /app/finaudit/
COPY release-lock.json /app/release-lock.json
COPY deploy/verify_finaudit_payload.py /tmp/verify_finaudit_payload.py
RUN python /tmp/verify_finaudit_payload.py /app/finaudit /app/release-lock.json
RUN PYTHONPATH=/app/finaudit/src python -c \
    "from service.api import coverage_endpoint; code, body = coverage_endpoint(); assert code == 200 and body['counts']['real'] > 0"

# Writable runtime dirs (ephemeral on HF Spaces — restart wipes them, by design)
RUN mkdir -p data/raw data/parsed data/results data/_web_jobs data/parsed_text logs

# HF Spaces / Docker runs as uid 1000 by default; align ownership
RUN useradd -m -u 1000 user && chown -R user:user /app
USER user

ENV PYTHONUNBUFFERED=1 \
    PYTHONDONTWRITEBYTECODE=1 \
    PYTHONPATH=/app/finaudit/src \
    AUTH_MODE=supabase \
    REQUIRE_AUDIT=1 \
    PORT=7860

EXPOSE 7860

# Web server: uvicorn binds 0.0.0.0 (container network, NOT 127.0.0.1 like local)
CMD ["python", "-m", "uvicorn", "api.main:app", "--host", "0.0.0.0", "--port", "7860"]
