# AgentCore Runtime requires a linux/arm64 image exposing the app on 8080.
# Build explicitly for arm64 even on an x86 dev machine:
#   docker buildx build --platform linux/arm64 -t sre-orchestrator:latest --load .
FROM --platform=linux/arm64 python:3.12-slim

WORKDIR /app

RUN apt-get update \
    && apt-get install -y --no-install-recommends git \
    && rm -rf /var/lib/apt/lists/*

COPY requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt

COPY src/ .

EXPOSE 8080

# opentelemetry-instrument is what the AgentCore samples wrap the entrypoint
# with for out-of-the-box tracing; drop the wrapper if you're not exporting
# traces to the AgentCore observability endpoint.
CMD ["python", "app.py"]
