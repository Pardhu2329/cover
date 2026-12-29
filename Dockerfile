FROM python:3.12-slim

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    COVER_DB=/data/cover.db

WORKDIR /app
COPY pyproject.toml README.md LICENSE ./
COPY cover ./cover
COPY fixtures ./fixtures
COPY scripts ./scripts

RUN pip install --no-cache-dir . \
    && useradd --create-home cover \
    && mkdir -p /data \
    && chown cover:cover /data

USER cover
EXPOSE 8765

ENTRYPOINT ["cover"]
# First run:   docker run --rm cover init --pack fixtures/policy_pack/core.yaml
# Then:        docker run --rm -p 8765:8765 cover web --host 0.0.0.0 --port 8765
CMD ["--help"]
