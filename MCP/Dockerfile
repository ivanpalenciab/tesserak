# =====================================================================
# Stage 1: Construcción del entorno virtual con dependencias de runtime
# =====================================================================
FROM python:3.12-slim AS builder

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    PIP_NO_CACHE_DIR=1 \
    PIP_DISABLE_PIP_VERSION_CHECK=1

WORKDIR /build

RUN python -m venv /opt/venv
ENV PATH="/opt/venv/bin:$PATH"

COPY pyproject.toml README.md ./
COPY src ./src

# Instala únicamente el paquete y sus dependencias de runtime (sin pytest/dev)
RUN pip install --upgrade pip setuptools wheel \
    && pip install .

# =====================================================================
# Stage 2: Imagen final liviana sin privilegios de root
# =====================================================================
FROM python:3.12-slim AS runtime

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    PATH="/opt/venv/bin:$PATH" \
    MCP_TRANSPORT=streamable-http \
    MCP_HOST=0.0.0.0 \
    MCP_PORT=8090 \
    MCP_ENABLE_WRITE_TOOLS=false

RUN apt-get update \
    && apt-get install -y --no-install-recommends ca-certificates tzdata \
    && rm -rf /var/lib/apt/lists/* \
    && groupadd --system tesserak \
    && useradd --system --gid tesserak --no-create-home tesserak

WORKDIR /app

COPY --from=builder /opt/venv /opt/venv

USER tesserak

EXPOSE 8090

HEALTHCHECK --interval=15s --timeout=5s --start-period=10s --retries=3 \
    CMD python -c "import os, sys, urllib.request; port = os.getenv('MCP_PORT', '8090'); r = urllib.request.urlopen(f'http://127.0.0.1:{port}/health', timeout=3); sys.exit(0 if r.status == 200 else 1)"

ENTRYPOINT ["tesserak-mcp"]
