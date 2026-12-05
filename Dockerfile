# Pinned by digest (multi-arch index: linux/amd64 and linux/arm64, so it also
# runs natively on Apple Silicon).
FROM python:3.11.11-slim-bookworm@sha256:081075da77b2b55c23c088251026fb69a7b2bf92471e491ff5fd75c192fd38e5

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    PYTHONHASHSEED=0 \
    PIP_NO_CACHE_DIR=1 \
    PIP_DISABLE_PIP_VERSION_CHECK=1 \
    PYTHONPATH=/app/src

WORKDIR /app

# Dependencies first (cached layer). --require-hashes makes the build fail
# if any package or transitive dependency differs from the lockfile.
COPY requirements.lock .
RUN pip install --require-hashes -r requirements.lock

COPY pyproject.toml README.md ./
COPY src ./src
COPY data ./data
COPY tests ./tests

RUN useradd --create-home --uid 10001 auditor && mkdir -p /app/out && chown -R auditor /app
USER auditor

# One command: prove the invariants (test suite), then run the end-to-end
# demo (generate 20k calls -> audit -> benchmark -> HTML report).
CMD ["sh", "-c", "python -m pytest -q -p no:cacheprovider && python -m voiceaudit demo --n 20000 --out /app/out"]
