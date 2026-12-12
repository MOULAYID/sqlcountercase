# Docker and GitHub Actions

## Run the Docker image

Build and smoke-test the Linux image from the repository root:

```sh
docker build --tag sqlcountercase:local .
python scripts/smoke_docker.py sqlcountercase:local
```

The image uses a digest-pinned Python base and installs the SQLCountercase
wheel. The entry point is the compatible `queryproof` CLI, and it runs as
UID and GID 10001 by default. The image needs network access to build.
Comparison and replay can run with networking disabled and a read-only
container filesystem. [Docker build practices](https://docs.docker.com/build/building/best-practices/)

On a Linux host with a non-root account, the following commands mount
a temporary directory for the schema and witness. Pass the host UID
and GID so the container can create the witness in that directory.

```sh
data_dir=$(mktemp -d)
cp examples/count_null.schema.json "$data_dir/schema.json"
docker run --rm --network none --read-only --user "$(id -u):$(id -g)" \
  --mount "type=bind,source=$data_dir,target=/data" sqlcountercase:local \
  compare --schema /data/schema.json \
  --left 'SELECT COUNT(*) FROM observations' \
  --right 'SELECT COUNT(value) FROM observations' \
  --witness-out /data/count-null.witness.json
docker run --rm --network none --read-only --user "$(id -u):$(id -g)" \
  --mount "type=bind,source=$data_dir,target=/data,readonly" sqlcountercase:local \
  replay /data/count-null.witness.json
```

Run the commands separately in shells that exit on errors. Comparison
exits 1 when it finds the expected counterexample, and replay exits 0
on confirmation. Use the same image build for replay because a version 1
witness requires the exact recorded SQLite version. The witness is also
available in the comparison result on stdout, which allows the input
mount to stay read-only. [CLI exit statuses](cli.md#output-and-process-status)

## Use the reusable GitHub Action

Save this workflow as `.github/workflows/sql-regression.yml` in your
repository. It creates a synthetic schema, finds the expected regression,
and replays the witness. The action is pinned to a public commit.

```yaml
name: SQL regression example

on:
  pull_request:

permissions:
  contents: read

jobs:
  compare:
    runs-on: ubuntu-24.04
    steps:
      - uses: actions/checkout@3d3c42e5aac5ba805825da76410c181273ba90b1
        with:
          persist-credentials: false
      - name: Create the example schema
        run: |
          cat > schema.json <<'JSON'
          {"tables":[{"name":"observations","columns":[{"name":"value","type":"INTEGER","nullable":true}],"primary_key":null,"foreign_keys":[]}]}
          JSON
      - id: compare
        uses: MOULAYID/sqlcountercase@f73523ee22ceb28a8fb89c41857ead50d45a0ac7
        with:
          schema: schema.json
          left: SELECT COUNT(*) FROM observations
          right: SELECT COUNT(value) FROM observations
          witness-out: count-null.witness.json
          fail-on-counterexample: 'false'
      - name: Check that the demonstration found the regression
        env:
          VERDICT: ${{ steps.compare.outputs.verdict }}
        run: test "$VERDICT" = COUNTEREXAMPLE_FOUND
      - id: replay
        uses: MOULAYID/sqlcountercase@f73523ee22ceb28a8fb89c41857ead50d45a0ac7
        with:
          operation: replay
          witness: count-null.witness.json
```

Replace the example schema and queries with yours. For a regression
gate, omit `fail-on-counterexample: 'false'`. The example sets it so
the workflow can continue to replay.

Paths are relative to the workflow workspace unless absolute. The comparison
requires `schema`, `left`, and `right`. Optional inputs are
`max-fixtures`, `max-rows-per-table`, `integer-domain`, `timeout-seconds`,
and `witness-out`. Replay requires `witness` and accepts `timeout-seconds`.
The action exposes the CLI's `verdict` and original `exit-code` as step
outputs. A counterexample fails the comparison step by default.
`fail-on-counterexample: 'false'` lets the workflow continue after
that verdict while preserving the original exit code in the output.
Replay mismatches, limits, and other CLI errors still fail their steps.

The integration CI job exercises both operations through the local action
and tests the Docker image. The action passes input SQL as process arguments,
and SQLCountercase applies its regular SQLite admission and execution limits.
