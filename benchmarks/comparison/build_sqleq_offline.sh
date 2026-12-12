#!/bin/sh
set -eu

export LC_ALL=C TZ=UTC SOURCE_DATE_EPOCH=1796950034
export CARGO_INCREMENTAL=0 CARGO_BUILD_JOBS="${CARGO_BUILD_JOBS:-4}"
export CARGO_TARGET_DIR=/build/target
mkdir -p /build/runtime/sqleq "$CARGO_TARGET_DIR/debug/postgresql"
cd /inputs
unzip -q sqleq.zip -d /build
dpkg -i debs/*.deb
tar -xf vendor.tar -C /build
tar -xf postgresql.tar.gz -C "$CARGO_TARGET_DIR/debug/postgresql"
pg_name=postgresql-17.11.0-x86_64-unknown-linux-gnu
"$CARGO_TARGET_DIR/debug/postgresql/$pg_name/bin/postgres" --version
rustc --version
cd /build/sqleq-a457a973a568cd66be79f3583ac32b526c32e774
cargo build --frozen --no-default-features --features fuzz --bin sqleq-fuzz \
    --config 'source.crates-io.replace-with="locked-vendor"' \
    --config 'source.locked-vendor.directory="/build/vendor"'
install -m 755 "$CARGO_TARGET_DIR/debug/sqleq-fuzz" /build/runtime/sqleq/
strip /build/runtime/sqleq/sqleq-fuzz
mv "$CARGO_TARGET_DIR/debug/postgresql" /build/runtime/sqleq/
tar --format=gnu --sort=name --mtime="@$SOURCE_DATE_EPOCH" \
    --owner=0 --group=0 --numeric-owner \
    -cf /output/sqleq-runtime.tar -C /build/runtime sqleq
