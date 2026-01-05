# deployment/voice-agent-server/Dockerfile

FROM python:3.12.3

# install uv
RUN pip install --no-cache-dir uv

# set working directory
WORKDIR /app

# copy pyproject.toml first for better layer caching
COPY pyproject.toml ./

# copy source code - needed for local package build
COPY src/ ./src/

# create venv and install dependencies from pyproject.toml and install package in editable mode
RUN uv venv && \
    uv pip install --python .venv/bin/python -e . && \
    rm -rf /root/.cache/uv

# copy remaining files
COPY deployment/ ./deployment/
COPY README.md ./

ENV PYTHONPATH=/app/src:$PYTHONPATH

EXPOSE 8000

# entry point: run FastAPI server using venv
CMD [".venv/bin/uvicorn", "servers.voice_agent_server:app", "--host", "0.0.0.0", "--port", "8000"]
