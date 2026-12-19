"use strict";

const path = require("node:path");
const {TextDecoder} = require("node:util");
const fs = require("node:fs/promises");

const COMPARE_BYTES = 256 * 1024;
const WITNESS_BYTES = 8 * 1024 * 1024;

function assertSize(text, maximum, label) {
  if (Buffer.byteLength(text, "utf8") > maximum) {
    throw new Error(`${label} exceeds the ${maximum / 1024} KiB limit.`);
  }
}

function parseObject(text, label) {
  let value;
  try {
    value = JSON.parse(text);
  } catch {
    throw new Error(`${label} must contain valid JSON.`);
  }
  if (value === null || typeof value !== "object" || Array.isArray(value)) {
    throw new Error(`${label} must be a JSON object.`);
  }
  return value;
}

async function readSchema(filename, {constants, open, stat} = fs) {
  const {O_RDONLY, O_NONBLOCK} = constants;
  const nonblocking = typeof O_NONBLOCK === "number" && O_NONBLOCK > 0;
  if (!nonblocking) {
    // Preserve the early pathname check on platforms without nonblocking open.
    const attributes = await stat(filename);
    if (!attributes.isFile() || attributes.size > COMPARE_BYTES) {
      throw new Error("Choose a local fixture schema file of at most 256 KiB.");
    }
  }
  const file = await open(filename, nonblocking ? O_RDONLY | O_NONBLOCK : "r");
  try {
    const stat = await file.stat();
    if (!stat.isFile() || stat.size > COMPARE_BYTES) {
      throw new Error("Choose a local fixture schema file of at most 256 KiB.");
    }
    const buffer = Buffer.alloc(COMPARE_BYTES + 1);
    let offset = 0;
    while (offset < buffer.length) {
      const {bytesRead} = await file.read(buffer, offset, buffer.length - offset, offset);
      if (bytesRead === 0) break;
      offset += bytesRead;
    }
    if (offset > COMPARE_BYTES) {
      throw new Error("The fixture schema exceeds the 256 KiB limit.");
    }
    try {
      return new TextDecoder("utf-8", {fatal: true}).decode(buffer.subarray(0, offset));
    } catch (error) {
      throw new Error("The fixture schema must be UTF-8 JSON.", {cause: error});
    }
  } finally {
    await file.close();
  }
}

function workspaceSchema(root, relativePath) {
  if (path.isAbsolute(relativePath)) {
    throw new Error("QueryProof: Schema Path must be relative to the workspace.");
  }
  const resolved = path.resolve(root, relativePath);
  const relative = path.relative(root, resolved);
  if (!relative || relative === ".." || relative.startsWith(`..${path.sep}`) || path.isAbsolute(relative)) {
    throw new Error("QueryProof: Schema Path must name a file inside the workspace.");
  }
  return resolved;
}

function serverExecutable(setting) {
  if (setting === "") return process.platform === "win32" ? "queryproof.exe" : "queryproof";
  if (typeof setting !== "string" || !path.isAbsolute(setting)) {
    throw new Error("QueryProof: Executable must be an absolute path.");
  }
  if (process.platform === "win32" && path.extname(setting).toLowerCase() !== ".exe") {
    throw new Error("QueryProof: Executable must point to queryproof.exe on Windows.");
  }
  return setting;
}

function comparisonArguments(schemaText, left, right, limits) {
  if (!left.trim() || !right.trim()) throw new Error("Provide both baseline and candidate SQL.");
  const {maxFixtures, timeoutSeconds, maxRowsPerTable, integerDomain} = limits;
  if (!Number.isInteger(maxFixtures) || maxFixtures < 0 || maxFixtures > 1000) {
    throw new Error("Maximum fixtures must be an integer from 0 to 1,000.");
  }
  if (!(typeof timeoutSeconds === "number" && timeoutSeconds > 0 && timeoutSeconds <= 3)) {
    throw new Error("Timeout must be greater than zero and at most 3 seconds.");
  }
  if (!Number.isInteger(maxRowsPerTable) || maxRowsPerTable < 0 || maxRowsPerTable > 8) {
    throw new Error("Rows per table must be an integer from 0 to 8.");
  }
  if (!Array.isArray(integerDomain) || integerDomain.length < 1 || integerDomain.length > 32
      || integerDomain.some((cell) => !Number.isSafeInteger(cell))
      || new Set(integerDomain).size !== integerDomain.length) {
    throw new Error("The integer domain must contain 1 to 32 distinct JavaScript-safe integers.");
  }
  const body = {
    schema: parseObject(schemaText, "Fixture schema"),
    left, right,
    max_fixtures: maxFixtures,
    timeout_seconds: timeoutSeconds,
    max_rows_per_table: maxRowsPerTable,
    integer_domain: integerDomain,
  };
  assertSize(JSON.stringify(body), COMPARE_BYTES, "The comparison request");
  return body;
}

function replayArguments(text) {
  assertSize(text, WITNESS_BYTES, "The witness");
  return {witness: parseObject(text, "Witness")};
}

module.exports = {
  COMPARE_BYTES, assertSize, comparisonArguments, readSchema, replayArguments, serverExecutable, workspaceSchema,
};
