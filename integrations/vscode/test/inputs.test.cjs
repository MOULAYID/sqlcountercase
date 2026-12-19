"use strict";

const assert = require("node:assert/strict");
const {test} = require("node:test");
const {mkdtemp, writeFile, unlink, rmdir, rm, symlink} = require("node:fs/promises");
const {tmpdir} = require("node:os");
const path = require("node:path");
const {comparisonArguments, readSchema, replayArguments, serverExecutable, workspaceSchema} = require("../src/inputs.cjs");
const {decodeResult} = require("../src/mcp.cjs");
const manifest = require("../package.json");

const limits = {maxFixtures: 100, timeoutSeconds: 2, maxRowsPerTable: 2, integerDomain: [-1, 0, 1]};

test("comparison sends inline SQL and explicit MCP budgets", () => {
  const args = comparisonArguments('{"tables":[]}', "SELECT a FROM t", "SELECT b FROM t", limits);
  assert.deepEqual(args, {
    schema: {tables: []},
    left: "SELECT a FROM t",
    right: "SELECT b FROM t",
    max_fixtures: 100,
    timeout_seconds: 2,
    max_rows_per_table: 2,
    integer_domain: [-1, 0, 1],
  });
});

test("invalid inputs and requests over the transport caps are rejected", () => {
  assert.throws(() => comparisonArguments("{", "a", "b", limits), /valid JSON/);
  assert.throws(() => comparisonArguments("{}", " ", "b", limits), /both baseline/);
  assert.throws(() => comparisonArguments("{}", "a", "b".repeat(256 * 1024), limits), /256 KiB/);
  assert.throws(() => comparisonArguments("{}", "a", "b", {...limits, maxFixtures: 1001}), /1,000/);
  assert.throws(() => comparisonArguments("{}", "a", "b", {...limits, timeoutSeconds: 0}), /Timeout/);
  assert.throws(() => comparisonArguments("{}", "a", "b", {...limits, maxRowsPerTable: 9}), /Rows per table/);
  assert.throws(() => comparisonArguments("{}", "a", "b", {...limits, integerDomain: [2 ** 53]}), /safe integers/);
  assert.throws(() => comparisonArguments("{}", "a", "b", {...limits, integerDomain: [1, 1]}), /distinct/);
  assert.throws(() => replayArguments(" ".repeat(8 * 1024 * 1024 + 1)), /8192 KiB/);
});

test("replay preserves exact version 1 cell strings", () => {
  assert.deepEqual(replayArguments('{"fixture":{"t":[["9223372036854775807"]]}}'), {
    witness: {fixture: {t: [["9223372036854775807"]]}},
  });
});

test("schema reading enforces the byte cap and valid UTF-8", async () => {
  const root = await mkdtemp(path.join(tmpdir(), "queryproof-schema-"));
  const file = path.join(root, "fixture.json");
  try {
    await writeFile(file, '{"tables":[]}');
    assert.equal(await readSchema(file), '{"tables":[]}');
    await writeFile(file, Buffer.alloc(256 * 1024 + 1));
    await assert.rejects(readSchema(file), /256 KiB/);
    await writeFile(file, Buffer.from([255]));
    await assert.rejects(readSchema(file), /UTF-8/);
  } finally {
    await unlink(file);
    await rmdir(root);
  }
});

test("schema reading checks the opened descriptor when nonblocking open is available", async () => {
  let closed = false;
  const io = {
    constants: {O_RDONLY: 0, O_NONBLOCK: 4},
    stat: async () => assert.fail("the nonblocking path must not pre-stat the pathname"),
    open: async (filename, flags) => {
      assert.equal(filename, "fixture.json");
      assert.equal(flags, 4);
      return {
        stat: async () => ({isFile: () => false, size: 0}),
        read: async () => assert.fail("only a regular file can be read"),
        close: async () => { closed = true; },
      };
    },
  };
  await assert.rejects(readSchema("fixture.json", io), /Choose a local fixture schema/);
  assert.equal(closed, true);
});

test("schema reading keeps the pathname guard when nonblocking open is unavailable", async () => {
  const expected = '{"tables":[]}';
  const events = [];
  const attributes = {isFile: () => true, size: Buffer.byteLength(expected)};
  const io = {
    constants: {O_RDONLY: 0},
    stat: async () => { events.push("path stat"); return attributes; },
    open: async (filename, flags) => {
      assert.equal(filename, "fixture.json");
      assert.equal(flags, "r");
      events.push("open");
      return {
        stat: async () => { events.push("fd stat"); return attributes; },
        read: async (buffer, offset, length, position) => ({
          bytesRead: position === 0 ? buffer.write(expected, offset, length) : 0,
        }),
        close: async () => { events.push("close"); },
      };
    },
  };
  assert.equal(await readSchema("fixture.json", io), expected);
  assert.deepEqual(events, ["path stat", "open", "fd stat", "close"]);
});

test("schema reading can still follow a local link to an ordinary fixture", async (t) => {
  const root = await mkdtemp(path.join(tmpdir(), "queryproof-schema-link-"));
  t.after(() => rm(root, {recursive: true, force: true}));
  const file = path.join(root, "fixture.json");
  const link = path.join(root, "linked-fixture.json");
  await writeFile(file, '{"tables":[]}');
  try {
    await symlink(file, link, "file");
  } catch (error) {
    if (process.platform !== "win32" || !["EACCES", "EPERM"].includes(error.code)) throw error;
    t.skip("creating a file link on Windows can require additional privileges");
    return;
  }
  assert.equal(await readSchema(link), '{"tables":[]}');
});

test("workspace settings cannot use a parent path or an executable command line", () => {
  assert.equal(manifest.capabilities.untrustedWorkspaces.supported, false);
  assert.equal(manifest.contributes.configuration.properties["queryproof.executable"].scope, "machine");
  const root = path.resolve("workspace");
  assert.equal(workspaceSchema(root, "sql/schema.json"), path.join(root, "sql", "schema.json"));
  assert.throws(() => workspaceSchema(root, "../schema.json"), /inside the workspace/);
  assert.throws(() => workspaceSchema(root, path.resolve("schema.json")), /relative/);
  assert.throws(() => serverExecutable("queryproof mcp"), /absolute path/);
  assert.equal(serverExecutable(""), process.platform === "win32" ? "queryproof.exe" : "queryproof");
});

test("worker reports preserve verdicts and the distinction between domain and tool errors", () => {
  assert.deepEqual(decodeResult({structuredContent: {verdict: "INCONCLUSIVE"}, content: []}), {
    report: {verdict: "INCONCLUSIVE"}, isError: false,
  });
  assert.deepEqual(decodeResult({content: [{type: "text", text: '{"verdict":"INVALID_INPUT"}'}], isError: true}), {
    report: {verdict: "INVALID_INPUT"}, isError: true,
  });
  assert.throws(() => decodeResult({content: [{type: "text", text: "error"}]}), /JSON report/);
});
