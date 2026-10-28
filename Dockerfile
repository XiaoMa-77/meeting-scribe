FROM python:3.12-slim

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    HF_HOME=/models/huggingface \
    HF_ENDPOINT=https://hf-mirror.com \
    OMP_NUM_THREADS=4 \
    OPENBLAS_NUM_THREADS=4

WORKDIR /app
RUN groupadd --gid 10001 scribe && useradd --uid 10001 --gid scribe --create-home scribe \
    && mkdir -p /models/huggingface && chown -R scribe:scribe /models

# CPU wheels avoid downloading the CUDA runtime on ordinary VPS machines.
RUN pip install --no-cache-dir 'torch>=2.6,<3' --index-url https://download.pytorch.org/whl/cpu
COPY pyproject.toml README.md LICENSE ./
COPY src ./src
RUN pip install --no-cache-dir '.[asr,mt,web]' 'transformers>=4.50,<5' \
    'sacremoses>=0.1,<1' 'zhconv>=1.4,<2'

USER scribe
EXPOSE 8000
HEALTHCHECK --interval=30s --timeout=5s --start-period=60s --retries=3 \
    CMD python -c "import urllib.request; urllib.request.urlopen('http://127.0.0.1:8000/health', timeout=3)"
CMD ["scribe-web"]
