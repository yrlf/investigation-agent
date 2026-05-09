# syntax=docker/dockerfile:1.7

FROM python:3.12-slim AS builder
WORKDIR /app
ENV PIP_DISABLE_PIP_VERSION_CHECK=1 PIP_NO_CACHE_DIR=1
COPY requirements.txt ./
RUN pip install --user -r requirements.txt

FROM python:3.12-slim AS runtime
ENV PYTHONDONTWRITEBYTECODE=1 PYTHONUNBUFFERED=1
WORKDIR /app

# bring deps from builder
COPY --from=builder /root/.local /root/.local
ENV PATH=/root/.local/bin:$PATH

# project files
COPY src ./src
COPY scripts ./scripts
COPY webui ./webui
COPY data/openrca_sample ./data/openrca_sample

RUN useradd --create-home --shell /bin/bash appuser \
    && chown -R appuser:appuser /app /root/.local
USER appuser

EXPOSE 8000

# Healthcheck pings the WebUI /api/health endpoint
HEALTHCHECK --interval=30s --timeout=5s --retries=3 --start-period=20s \
    CMD python -c "import urllib.request,sys; \
        sys.exit(0) if urllib.request.urlopen('http://127.0.0.1:8000/api/health', timeout=2).status == 200 else sys.exit(1)"

CMD ["uvicorn", "webui.backend.app:app", "--host", "0.0.0.0", "--port", "8000"]
