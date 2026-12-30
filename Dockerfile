# syntax=docker/dockerfile:1
# All ois commands, Sigstore verification included. Base images pinned by digest.

FROM ghcr.io/astral-sh/uv:0.14.0@sha256:63f073253f2826c7776cfd6072c08003422c4ada0ed87c7edc734ad2358f2c7f AS uv

# The wheel and the locked runtime dependencies with their hashes.
FROM python:3.15.3-slim-trixie@sha256:0f67aa500f18586fe4e9bb124c4431661e28e5254fddab76027fc8b8fc751b8a AS build
COPY --from=uv /uv /usr/local/bin/uv
WORKDIR /src
COPY pyproject.toml uv.lock README.md LICENSE ./
COPY src ./src
RUN uv build --wheel --out-dir /dist \
 && uv export --frozen --no-dev --extra sigstore --no-emit-project --output-file /dist/requirements.txt

FROM python:3.15.3-slim-trixie@sha256:0f67aa500f18586fe4e9bb124c4431661e28e5254fddab76027fc8b8fc751b8a
LABEL org.opencontainers.image.title="ois-tools" \
      org.opencontainers.image.description="Reference tools for the Open Intent Schema (OIS): validate, record and attest what was required, built and proven" \
      org.opencontainers.image.authors="Open Intent Schema editors <editors@openintentschema.io>" \
      org.opencontainers.image.vendor="Open Intent Schema" \
      org.opencontainers.image.url="https://openintentschema.io" \
      org.opencontainers.image.source="https://github.com/openintentschema/tools" \
      org.opencontainers.image.documentation="https://openintentschema.io/develop/tools/" \
      org.opencontainers.image.licenses="Apache-2.0"

# git for ois junit, ois cucumber, ois measure and ois record, trusting checkouts of any owner.
RUN apt-get update \
 && apt-get install --yes --no-install-recommends git \
 && rm -rf /var/lib/apt/lists/* \
 && git config --system --add safe.directory '*'

ENV PIP_DISABLE_PIP_VERSION_CHECK=1 PIP_NO_CACHE_DIR=1 PIP_ROOT_USER_ACTION=ignore
RUN --mount=type=bind,from=build,source=/dist,target=/dist \
    pip install --require-hashes --requirement /dist/requirements.txt \
 && pip install --no-deps /dist/*.whl

# HOME for any --user.
ENV HOME=/tmp
USER 65532:65532
WORKDIR /work
# Arguments after the image name go to ois.
ENTRYPOINT ["ois"]
CMD ["--help"]
