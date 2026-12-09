FROM python:3.12.16-slim-trixie

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    PIP_DISABLE_PIP_VERSION_CHECK=1 \
    API_HOST=0.0.0.0 \
    API_PORT=8000

WORKDIR /opt/drsim-build

COPY docker/backend-requirements.txt ./

RUN python -m pip install --no-cache-dir \
    --only-binary=:all: \
    -r backend-requirements.txt

COPY pyproject.toml README.md ./
COPY src/ ./src/

RUN python -m pip install --no-cache-dir --no-deps . \
    && python -m pip check

WORKDIR /srv/drsim

USER 10001:10001

EXPOSE 8000

CMD ["python", "-m", "drsim.backend"]
