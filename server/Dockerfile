FROM node:24-slim AS panel
WORKDIR /panel
COPY frontend/package.json frontend/package-lock.json ./
RUN npm ci --no-audit --no-fund
COPY frontend/ ./
RUN npm run build

FROM python:3.13-slim AS base
ENV PYTHONUNBUFFERED=1 PYTHONDONTWRITEBYTECODE=1 PLAYWRIGHT_BROWSERS_PATH=/opt/browsers
WORKDIR /srv
COPY requirements.txt ./
# libatomic1: needed by Playwright's bundled Node, missing from the slim image.
RUN apt-get update \
    && apt-get install -y --no-install-recommends libatomic1 fonts-noto-cjk \
    && pip install --no-cache-dir -r requirements.txt \
    && playwright install --with-deps --only-shell chromium \
    && rm -rf /var/lib/apt/lists/*
COPY app ./app

# docker build --target test -t mcl-sign-in-server-test . && docker run --rm mcl-sign-in-server-test
FROM base AS test
COPY requirements-dev.txt pytest.ini ./
RUN pip install --no-cache-dir -r requirements-dev.txt
COPY tests ./tests
COPY --from=panel /panel/dist ./app/static
CMD ["pytest", "-q"]

FROM base AS server
COPY --from=panel /panel/dist ./app/static
RUN useradd --uid 10001 --create-home app && mkdir /data && chown app /data
USER app
VOLUME /data
EXPOSE 8080
HEALTHCHECK --interval=30s --timeout=5s --start-period=20s \
    CMD ["python", "-c", "import urllib.request as u; u.urlopen('http://127.0.0.1:8080/api/health', timeout=4)"]
CMD ["python", "-m", "app.main"]
