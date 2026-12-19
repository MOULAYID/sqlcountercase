FROM python:3.14-alpine3.24@sha256:7b597db30a536e6b47356692e0f693f55560653c21f04c610611ed80e02911b2 AS build

WORKDIR /build
COPY pyproject.toml README.md LICENSE ./
COPY src/ src/
RUN python -m pip wheel --no-deps --no-cache-dir --wheel-dir /wheels . \
    && python -m venv --without-pip /opt/queryproof \
    && python -m pip --python /opt/queryproof/bin/python install --no-deps --no-index /wheels/*.whl

FROM python:3.14-alpine3.24@sha256:7b597db30a536e6b47356692e0f693f55560653c21f04c610611ed80e02911b2

# Keep Alpine's CVE-2026-140044 fix as a floor; mirrors retire old revisions.
RUN apk add --no-cache --upgrade \
    'busybox>=1.37.0-r32' 'busybox-binsh>=1.37.0-r32' 'ssl_client>=1.37.0-r32'

# Remove the base image's installer and the wheel that can bootstrap it again.
RUN python -m pip uninstall --yes pip \
    && rm -rf /usr/local/lib/python3.14/ensurepip
COPY --from=build /opt/queryproof /opt/queryproof
ENV PYTHONDONTWRITEBYTECODE=1
WORKDIR /work
USER 10001:10001
ENTRYPOINT ["/opt/queryproof/bin/queryproof"]
CMD ["--help"]
