FROM python:3.11-slim

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    PIP_NO_CACHE_DIR=1 \
    PIP_DISABLE_PIP_VERSION_CHECK=1

RUN apt-get update \
 && apt-get install -y --no-install-recommends tesseract-ocr tesseract-ocr-eng libglib2.0-0 \
 && rm -rf /var/lib/apt/lists/*

WORKDIR /srv

# CPU-only PyTorch first, so the CUDA build is never downloaded.
RUN pip install torch==2.15.0 --index-url https://download.pytorch.org/whl/cpu

COPY backend/requirements.txt backend/requirements-dev.txt ./backend/
RUN pip install -r backend/requirements-dev.txt

# Bake the embedding model into the image so nothing is downloaded at run time.
ENV HF_HOME=/opt/huggingface
RUN python -c "from sentence_transformers import SentenceTransformer; SentenceTransformer('sentence-transformers/all-MiniLM-L6-v2')" \
 && chmod -R a+rX /opt/huggingface

COPY pyproject.toml ./
COPY backend ./backend
COPY eval/*.py ./eval/
COPY eval/tests ./eval/tests

RUN useradd --create-home --uid 10001 app \
 && mkdir -p uploads \
 && chown app:app uploads

# REQUIRE_* make the test suite fail, not skip, when a dependency is missing in the container.
ENV PYTHONPATH=/srv/backend \
    ALEMBIC_CONFIG=/srv/backend/alembic.ini \
    COVERAGE_FILE=/tmp/.coverage \
    PYTEST_ADDOPTS="-o cache_dir=/tmp/pytest_cache" \
    HF_HUB_OFFLINE=1 \
    TOKENIZERS_PARALLELISM=false \
    REQUIRE_DB=1 \
    REQUIRE_TESSERACT=1 \
    REQUIRE_EMBEDDINGS=1

USER app

CMD ["uvicorn", "app.main:app", "--host", "0.0.0.0", "--port", "8000"]
