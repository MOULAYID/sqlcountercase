FROM python:3.14.0-bookworm@sha256:ec171bc30122c014f83f7756fe21c4ab26d33e7c4610a63a18da2728f9ed33f8

ARG SOURCE_DATE_EPOCH
RUN --mount=type=bind,target=/inputs \
    set -eu; \
    cd /inputs; \
    printf '%s  %s\n' \
      1921b49aa377cedf66d011b393197fb2c3335160376aa92cbce219e85387917f sqleq-runtime.tar \
      0b55aef40f8aa5c2773736485757c4dd88e418bef671d7bd4e1ef3ce3f47f9fa parseval.zip \
      | sha256sum --check; \
    tar -xf sqleq-runtime.tar -C /opt; \
    export PYTHONDONTWRITEBYTECODE=1 PIP_DISABLE_PIP_VERSION_CHECK=1 PYTHONHASHSEED=0; \
    python -m pip install --no-cache-dir --no-compile --no-index --no-deps \
      --find-links=/inputs/wheels --require-hashes -r reproducible-runtime.lock; \
    python -m pip install --no-cache-dir --no-compile --no-index --no-deps \
      --find-links=/inputs/wheels --require-hashes -r reproducible-backend.lock \
      --target /tmp/parseval-backend; \
    PATH="/tmp/parseval-backend/bin:$PATH" PYTHONPATH=/tmp/parseval-backend python -m pip install \
      --no-cache-dir --no-compile --no-index --no-deps --no-build-isolation /inputs/parseval.zip; \
    rm -rf /tmp/parseval-backend; \
    /opt/sqleq/postgresql/postgresql-17.11.0-x86_64-unknown-linux-gnu/bin/postgres --version; \
    useradd --create-home --uid 1000 --no-log-init benchmark; \
    chage --lastday "$((SOURCE_DATE_EPOCH / 86400))" benchmark

USER benchmark
