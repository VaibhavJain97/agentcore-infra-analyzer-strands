# AgentCore Runtime requires a linux/arm64 image serving HTTP on 8080.
# The platform is chosen at build time, so the same file also builds natively
# for local smoke tests:
#   docker buildx build --platform linux/arm64 -t sre-orchestrator:latest --load .   # what AgentCore runs
#   docker build -t sre-orchestrator:local .                                          # native, for local tests
FROM python:3.12-slim

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    PIP_NO_CACHE_DIR=1 \
    PIP_DISABLE_PIP_VERSION_CHECK=1

RUN apt-get update \
    && apt-get install -y --no-install-recommends git ca-certificates \
    && rm -rf /var/lib/apt/lists/*

WORKDIR /app

COPY requirements.txt .
RUN pip install -r requirements.txt

COPY src/ .

EXPOSE 8080
CMD ["python", "app.py"]
