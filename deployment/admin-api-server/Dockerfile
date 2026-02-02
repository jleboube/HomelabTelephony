# deployment/admin-api-server/Dockerfile
#
# Admin API Server
# REST API for managing the telephony system

FROM python:3.12.3

# Install uv for fast, deterministic builds
RUN pip install --no-cache-dir uv

# Install curl for healthchecks
RUN apt-get update && apt-get install -y --no-install-recommends curl && rm -rf /var/lib/apt/lists/*

WORKDIR /app

# Copy project files
COPY pyproject.toml ./
COPY src/ ./src/

# Install dependencies using uv
RUN uv venv && \
    uv pip install --python .venv/bin/python -e . && \
    uv pip install --python .venv/bin/python httpx && \
    rm -rf /root/.cache/uv

# Copy deployment files
COPY deployment/ ./deployment/
COPY README.md ./

# Set Python path
ENV PYTHONPATH=/app/src:$PYTHONPATH

# Default port
EXPOSE 4000

# Run the admin API server
CMD [".venv/bin/uvicorn", "servers.admin_api_server:app", "--host", "0.0.0.0", "--port", "4000"]
