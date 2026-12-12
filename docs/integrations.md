# Docker and GitHub Actions

## Run the Docker image

Build and smoke-test the Linux image from the repository root:

```sh
docker build --tag queryproof:local .
python scripts/smoke_docker.py queryproof:local
```

The image uses a digest-pinned Python base and installs the QueryProof
wheel. The entry point is the same `queryproof` CLI, and it runs as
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
  --mount "type=bind,source=$data_dir,target=/data" queryproof:local \
  compare --schema /data/schema.json \
  --left 'SELECT COUNT(*) FROM observations' \
  --right 'SELECT COUNT(value) FROM observations' \
  --witness-out /data/count-null.witness.json
docker run --rm --network none --read-only --user "$(id -u):$(id -g)" \
  --mount "type=bind,source=$data_dir,target=/data,readonly" queryproof:local \
  replay /data/count-null.witness.json
```

Run the commands separately in shells that exit on errors. Comparison
exits 1 when it finds the expected counterexample, and replay exits 0
on confirmation. Use the same image build for replay because a version 1
witness requires the exact recorded SQLite version. The witness is also
available in the comparison result on stdout, which allows the input
mount to stay read-only. [CLI exit statuses](cli.md#output-and-process-status)

## Use the reusable GitHub Action

Check out the repository containing your schema and queries before invoking
the action. The steps below work inside QueryProof's own workflows. For
another repository, replace `uses: ./` with
`uses: moulayID/queryproof@QUERYPROOF_COMMIT_SHA`, using the full SHA of
a published commit containing `action.yml`. The action installs from
that action checkout in a fresh Python 3.14 virtual environment.
[Composite action documentation](https://docs.github.com/en/actions/sharing-automations/creating-actions/creating-a-composite-action)

```yaml
- id: compare
  uses: ./
  with:
    schema: examples/count_null.schema.json
    left: SELECT COUNT(*) FROM observations
    right: SELECT COUNT(value) FROM observations
    witness-out: count-null.witness.json
    fail-on-counterexample: 'false'
- id: replay
  if: steps.compare.outputs.verdict == 'COUNTEREXAMPLE_FOUND'
  uses: ./
  with:
    operation: replay
    witness: count-null.witness.json
```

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
and QueryProof applies its regular SQLite admission and execution limits.
