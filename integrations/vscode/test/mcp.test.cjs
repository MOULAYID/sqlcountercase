"use strict";

const assert = require("node:assert/strict");
const {test} = require("node:test");
const {callQueryProof} = require("../src/mcp.cjs");

const executable = process.env.QUERYPROOF_TEST_EXECUTABLE;
const schema = {
  tables: [{
    name: "observations",
    columns: [{name: "value", type: "INTEGER", nullable: true}],
    primary_key: null, foreign_keys: [],
  }],
};
const comparison = {
  schema, left: "SELECT COUNT(*) FROM observations", right: "SELECT COUNT(value) FROM observations",
};

test("the VS Code MCP client compares, replays and preserves worker verdicts",
  {skip: !executable && "set QUERYPROOF_TEST_EXECUTABLE", timeout: 60000}, async () => {
    const found = await callQueryProof(executable, "compare_sql", comparison);
    assert.equal(found.isError, false);
    assert.equal(found.report.verdict, "COUNTEREXAMPLE_FOUND");
    assert.deepEqual(found.report.witness.fixture, {observations: [[null]]});
    const replay = await callQueryProof(executable, "replay_witness", {witness: found.report.witness});
    assert.equal(replay.isError, false);
    assert.equal(replay.report.verdict, "CONFIRMED");
    const limited = await callQueryProof(executable, "compare_sql", {...comparison, max_fixtures: 1});
    assert.equal(limited.isError, false);
    assert.equal(limited.report.verdict, "INCONCLUSIVE");
    const rejected = await callQueryProof(executable, "compare_sql", {...comparison, right: "DELETE FROM observations"});
    assert.equal(rejected.isError, true);
    assert.equal(rejected.report.verdict, "UNSUPPORTED");
  });

test("a cancelled operation never starts a server", async () => {
  const controller = new AbortController();
  controller.abort();
  await assert.rejects(
    callQueryProof("nonexistent-queryproof", "compare_sql", comparison, controller.signal),
    /abort/i,
  );
});
