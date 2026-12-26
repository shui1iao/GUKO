FROM python:3.13-slim
WORKDIR /app
ARG GUKO_VERSION=0.8.0
ARG GUKO_REVISION=unknown
# Official workflows provide the exact source URL. Local builds are not releases.
ARG GUKO_SOURCE_URL=""
ENV GUKO_VERSION=${GUKO_VERSION}
LABEL org.opencontainers.image.version=${GUKO_VERSION} \
      org.opencontainers.image.revision=${GUKO_REVISION} \
      org.opencontainers.image.source="https://github.com/shui1iao/GUKO" \
      org.opencontainers.image.url="${GUKO_SOURCE_URL}" \
      org.opencontainers.image.licenses="MIT AND AGPL-3.0-only" \
      org.opencontainers.image.description="GUKO official latest tools and read-only Kat integration; upstream report executor; minimal stable transport contracts"
ENV PYTHONDONTWRITEBYTECODE=1 PYTHONUNBUFFERED=1
RUN apt-get update \
 && apt-get install -y --no-install-recommends openssh-client sshpass ca-certificates fonts-dejavu-core fonts-noto-cjk fonts-noto-core curl gnupg librsvg2-bin chromium \
 && curl -fsSL https://deb.nodesource.com/setup_24.x | bash - \
 && apt-get install -y --no-install-recommends nodejs \
 && rm -rf /var/lib/apt/lists/*
COPY telegram-bot/requirements.txt /app/requirements.txt
RUN pip install --no-cache-dir -r /app/requirements.txt
RUN npm install -g playwright@1.59.1
ENV NODE_PATH=/usr/lib/node_modules PLAYWRIGHT_BROWSERS_PATH=/ms-playwright
COPY auth.py guko.py guko_chart_target.py guko_inventory.py guko_transport.py jiaoops.py job_storage.py kat_proxy.py panel_callbacks.py proxy_nodes.py stream_unified.py tool_sources.py /app/
COPY version.txt scripts/runtime_modules.txt /app/
# scripts/runtime_modules.txt is the shared list for Docker, CI and source ZIPs.
RUN xargs -n1 test -f < /app/runtime_modules.txt
RUN test "$GUKO_VERSION" = "$(cat /app/version.txt)" || { echo "GUKO_VERSION build argument differs from version.txt" >&2; exit 1; }
RUN python -c "import json, os; print(json.dumps({'version': os.environ['GUKO_VERSION'], 'revision': os.environ['GUKO_REVISION'], 'source_url': os.environ.get('GUKO_SOURCE_URL', '')}))" > /app/guko-build.json
COPY LICENSE LICENSES NOTICE-STREAM.md /app/licenses/
RUN mkdir -p /data/keys /data/media /data/results /data/tmp
COPY telegram-bot/bot.py telegram-bot/render_checkplace.py telegram-bot/render_ansi.js /app/
COPY telegram-bot/resources/checkplace-terminal/ /app/resources/checkplace-terminal/
# xyBarNQ is an operator-supplied private display font, not distributed here.
ENV CHECKPLACE_TERMINAL_FONT=/data/fonts/xyBarNQ.ttf
RUN node --check /app/render_ansi.js
# Fail the build if a required regular/bold/oblique face is missing. Private
# xyBarMono stays outside the public image; mount it via CHECKPLACE_GRAPH_FONT.
RUN python -c "from PIL import ImageFont; import render_checkplace as r; [ImageFont.truetype(getattr(r, name), 28) for name in ('DEFAULT_LATIN', 'DEFAULT_LATIN_ITALIC', 'DEFAULT_LATIN_BOLD', 'DEFAULT_LATIN_BOLD_ITALIC', 'DEFAULT_CJK', 'DEFAULT_CJK_BOLD', 'DEFAULT_SYMBOLS')]"
COPY telegram-bot/tools/ /app/tools/
ENV BGP_FETCH=/app/tools/bgp_fetch.py IPPURE_DOWNLOAD=/app/tools/download_ippure.js
CMD ["python", "/app/bot.py"]
