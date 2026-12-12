"use strict";

const path = require("node:path");
const {Client} = require("@modelcontextprotocol/sdk/client/index.js");
const {StdioClientTransport} = require("@modelcontextprotocol/sdk/client/stdio.js");
const {CallToolResultSchema} = require("@modelcontextprotocol/sdk/types.js");
const {version} = require("../package.json");

const CONNECT_TIMEOUT_MS = 20000;
const TOOL_TIMEOUT_MS = 10000;

function decodeResult(result) {
  let report = result.structuredContent;
  if (!report && result.content.length === 1 && result.content[0].type === "text") {
    try {
      report = JSON.parse(result.content[0].text);
    } catch {
      throw new Error("The MCP tool did not return a QueryProof JSON report.");
    }
  }
  if (!report || typeof report.verdict !== "string") {
    throw new Error("The MCP tool did not return a QueryProof verdict.");
  }
  return {report, isError: result.isError === true};
}

async function callQueryProof(executable, tool, args, signal) {
  const client = new Client({name: "queryproof-vscode", version});
  const transport = new StdioClientTransport({
    command: executable,
    args: ["mcp"],
    cwd: path.dirname(process.execPath),
    stderr: "pipe",
  });
  let diagnostic = "";
  transport.stderr?.on("data", (chunk) => {
    diagnostic += chunk.toString().slice(0, Math.max(0, 512 - diagnostic.length));
  });
  try {
    signal?.throwIfAborted();
    await client.connect(transport, {signal, timeout: CONNECT_TIMEOUT_MS});
    const result = await client.callTool({name: tool, arguments: args}, CallToolResultSchema, {
      signal, timeout: TOOL_TIMEOUT_MS,
    });
    return decodeResult(result);
  } catch (error) {
    const hint = diagnostic.trim().replace(/\s+/gu, " ");
    throw new Error(hint ? `${error.message} (${hint})` : error.message, {cause: error});
  } finally {
    await transport.close();
  }
}

module.exports = {callQueryProof, decodeResult};
