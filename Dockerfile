# syntax=docker/dockerfile:1.7
FROM python:3.12.8-slim-bookworm

ARG TARGETARCH
LABEL org.opencontainers.image.title="Deskbot" \
    org.opencontainers.image.version="0.3.6" \
    org.opencontainers.image.authors="fpc26" \
    org.opencontainers.image.url="https://github.com/fpc26" \
    org.opencontainers.image.source="https://github.com/fpc26/deskbot" \
    org.opencontainers.image.licenses="MIT"
ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    PIP_DISABLE_PIP_VERSION_CHECK=1 \
    PIP_NO_CACHE_DIR=1 \
    DATA_DIR=/data \
    PORT=8080 \
    VOSK_MODEL=/opt/models/vosk-model-small-en-us \
    PIPER_BIN=/opt/piper/piper \
    PIPER_VOICE=/opt/models/en_US-kristin-medium.onnx \
    LD_LIBRARY_PATH=/opt/piper

RUN apt-get update \
    && apt-get install -y --no-install-recommends \
        alsa-utils \
        ca-certificates \
        curl \
        libatomic1 \
        libgomp1 \
        unzip \
    && rm -rf /var/lib/apt/lists/* \
    && (getent group audio >/dev/null || groupadd -g 29 audio) \
    && groupadd -g 1000 deskbot \
    && useradd --uid 1000 --gid 1000 --groups audio --create-home --home-dir /home/deskbot deskbot \
    && mkdir -p /opt/models /opt/piper /data /app

WORKDIR /tmp/build
COPY requirements.txt /tmp/build/requirements.txt
RUN pip install --no-cache-dir -r /tmp/build/requirements.txt

# rhasspy/piper 2023.11.14-2 is the last MIT-licensed upstream binary release.
RUN set -eux; \
    arch="${TARGETARCH:-}"; \
    if [ -z "${arch}" ]; then \
      case "$(uname -m)" in \
        x86_64) arch=amd64 ;; \
        aarch64|arm64) arch=arm64 ;; \
      esac; \
    fi; \
    case "${arch}" in \
      amd64) PIPER_ASSET="piper_linux_x86_64.tar.gz" ;; \
      arm64) PIPER_ASSET="piper_linux_aarch64.tar.gz" ;; \
      *) echo "unsupported arch=${arch}" >&2; exit 1 ;; \
    esac; \
    curl -fsSL -o /tmp/piper.tgz "https://github.com/rhasspy/piper/releases/download/2023.11.14-2/${PIPER_ASSET}"; \
    tar -xzf /tmp/piper.tgz -C /opt; \
    rm -f /tmp/piper.tgz; \
    test -x /opt/piper/piper

RUN curl -fsSL -o /tmp/vosk.zip https://alphacephei.com/vosk/models/vosk-model-small-en-us-0.15.zip \
    && unzip -q /tmp/vosk.zip -d /opt/models \
    && mv /opt/models/vosk-model-small-en-us-0.15 /opt/models/vosk-model-small-en-us \
    && rm -f /tmp/vosk.zip \
    && curl -fsSL -o /opt/models/en_US-kristin-medium.onnx \
        "https://huggingface.co/rhasspy/piper-voices/resolve/v1.0.0/en/en_US/kristin/medium/en_US-kristin-medium.onnx?download=true" \
    && curl -fsSL -o /opt/models/en_US-kristin-medium.onnx.json \
        "https://huggingface.co/rhasspy/piper-voices/resolve/v1.0.0/en/en_US/kristin/medium/en_US-kristin-medium.onnx.json?download=true" \
    && curl -fsSL -o /opt/models/KRISTIN_MODEL_CARD \
        "https://huggingface.co/rhasspy/piper-voices/resolve/v1.0.0/en/en_US/kristin/medium/MODEL_CARD?download=true"

COPY app /app/app
COPY LICENSE THIRD_PARTY_NOTICES.md /app/
ENV PYTHONPATH=/app/app

RUN chown -R 1000:1000 /data /app /opt/models \
    && chmod 755 /opt/piper/piper

USER 1000:1000
WORKDIR /app
EXPOSE 8080
VOLUME ["/data"]
HEALTHCHECK --interval=30s --timeout=5s --start-period=40s --retries=3 \
    CMD python -c "import urllib.request; urllib.request.urlopen('http://127.0.0.1:8080/health', timeout=3)"

CMD ["python", "-m", "deskbot"]
