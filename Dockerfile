# SiliconAI: the app (API and dashboard) and the reproduction environment (Phase 11, ADR-025).
#
# Ubuntu 24.04 provides Yosys 0.33 and Verilator 5.020: the versions that built D3, whose
# features the app's models were trained on. The build fails if either version moves.
# Python packages come from requirements.lock (the versions the experiments ran with).
#
# Build:  docker build -t siliconai:local .
# Run:    docker compose up   (docs/deploy.md; publishes on 127.0.0.1 only)
FROM ubuntu:24.04@sha256:562111b88caa79c71391c0c4d3c2114a7d5c35915c20561fd893cb1e07929e6b

ENV DEBIAN_FRONTEND=noninteractive \
    PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    PIP_NO_CACHE_DIR=1 \
    PIP_DISABLE_PIP_VERSION_CHECK=1

RUN apt-get update \
 && apt-get install -y --no-install-recommends \
      python3 python3-venv yosys verilator iverilog time git ca-certificates \
 && rm -rf /var/lib/apt/lists/* \
 && yosys -V | grep -q "^Yosys 0\.33 " \
 && verilator --version | grep -q "^Verilator 5\.020 "

RUN python3 -m venv /opt/venv
ENV PATH=/opt/venv/bin:$PATH

WORKDIR /opt/siliconai
COPY requirements.lock .
# Optional build secret "pip_ca": a CA bundle for networks that re-terminate TLS (corporate or
# sandbox proxies). It is mounted only for these steps and never stored in a layer:
#   docker build --secret id=pip_ca,src=/path/to/ca.pem -t siliconai:local .
RUN --mount=type=secret,id=pip_ca,required=false \
    if [ -f /run/secrets/pip_ca ]; then export PIP_CERT=/run/secrets/pip_ca; fi \
 && pip install -r requirements.lock

COPY . .
RUN --mount=type=secret,id=pip_ca,required=false \
    if [ -f /run/secrets/pip_ca ]; then export PIP_CERT=/run/secrets/pip_ca; fi \
 && pip install --no-deps . \
 && useradd --system --uid 10001 --create-home --home-dir /home/siliconai siliconai \
 && mkdir -p /data \
 && chown siliconai:siliconai /data

USER 10001
ENV HOME=/home/siliconai \
    SILICONAI_HOME=/data \
    SILICONAI_APP_DB=/data/app.sqlite
VOLUME ["/data"]
EXPOSE 8000 8501
HEALTHCHECK --interval=30s --timeout=5s --start-period=90s \
  CMD ["python3", "-c", "import urllib.request; urllib.request.urlopen('http://127.0.0.1:8000/health', timeout=4)"]
# Inside the container the API must listen on all interfaces; publish it on the host's
# 127.0.0.1 only (compose.yaml). The Host allowlist still applies (SILICONAI_APP_ALLOWED_HOSTS).
CMD ["siliconai", "serve", "--host", "0.0.0.0", "--port", "8000"]
