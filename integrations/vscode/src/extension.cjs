"use strict";

const path = require("node:path");
const {realpath} = require("node:fs/promises");
const vscode = require("vscode");
const {
  COMPARE_BYTES, assertSize, comparisonArguments, readSchema, replayArguments, serverExecutable, workspaceSchema,
} = require("./inputs.cjs");
const {callQueryProof} = require("./mcp.cjs");

function captureSql() {
  const editor = vscode.window.activeTextEditor;
  if (!editor) throw new Error("Open an editor containing SQL.");
  if (!["file", "untitled"].includes(editor.document.uri.scheme)) {
    throw new Error("Open a local SQL file or an untitled editor.");
  }
  if (editor.selections.length !== 1) throw new Error("Select one SQL snippet or use the entire editor.");
  const sql = editor.selection.isEmpty ? editor.document.getText() : editor.document.getText(editor.selection);
  if (!sql.trim()) throw new Error("Enter or select a SELECT query.");
  assertSize(sql, COMPARE_BYTES, "The SQL input");
  return {sql, uri: editor.document.uri, name: path.basename(editor.document.fileName)};
}

async function chooseSchema(config, uri) {
  const configured = config.get("schemaPath", "").trim();
  if (configured) {
    const folders = vscode.workspace.workspaceFolders ?? [];
    const folder = vscode.workspace.getWorkspaceFolder(uri) ?? (folders.length === 1 ? folders[0] : undefined);
    if (folder?.uri.scheme !== "file") {
      throw new Error("A workspace-relative schema requires a local workspace folder.");
    }
    const root = await realpath(folder.uri.fsPath);
    const filename = await realpath(workspaceSchema(root, configured));
    return workspaceSchema(root, path.relative(root, filename));
  }
  const picked = await vscode.window.showOpenDialog({
    canSelectMany: false, filters: {"JSON schema": ["json"]}, openLabel: "Use fixture schema",
  });
  if (!picked?.length) return undefined;
  if (picked[0].scheme !== "file") throw new Error("Choose a local fixture schema file.");
  return picked[0].fsPath;
}

function activate(context) {
  const output = vscode.window.createOutputChannel("QueryProof");
  let baseline;
  let running = false;
  context.subscriptions.push(output);

  function register(name, action) {
    context.subscriptions.push(vscode.commands.registerCommand(name, async () => {
      if (!vscode.workspace.isTrusted) {
        vscode.window.showWarningMessage("QueryProof requires a trusted workspace.");
        return;
      }
      if (running) {
        vscode.window.showInformationMessage("A QueryProof operation is already running.");
        return;
      }
      try {
        running = true;
        return await action();
      } catch (error) {
        vscode.window.showErrorMessage(`QueryProof: ${error.message}`);
      } finally {
        running = false;
      }
    }));
  }

  async function run(tool, args, title) {
    const value = vscode.workspace.getConfiguration("queryproof").inspect("executable")?.globalValue ?? "";
    const executable = serverExecutable(value.trim());
    const result = await vscode.window.withProgress({
      location: vscode.ProgressLocation.Notification, title, cancellable: true,
    }, async (_progress, token) => {
      const controller = new AbortController();
      const listener = token.onCancellationRequested(() => controller.abort());
      if (token.isCancellationRequested) controller.abort();
      try {
        return await callQueryProof(executable, tool, args, controller.signal);
      } catch (error) {
        if (!token.isCancellationRequested) throw error;
      } finally {
        listener.dispose();
      }
    });
    if (!result) return undefined;
    const {report, isError} = result;
    output.clear();
    output.appendLine(JSON.stringify(report, null, 2));
    output.show(true);
    const verdict = report.verdict.toLowerCase().replaceAll("_", " ");
    const detail = report.message ?? report.diagnostic?.message;
    if (isError) {
      vscode.window.showWarningMessage(`QueryProof: ${verdict}${detail ? ` — ${detail}` : ""}.`);
    } else {
      vscode.window.showInformationMessage(`QueryProof: ${verdict}.`);
    }
    if (tool === "compare_sql" && report.witness) {
      const witness = await vscode.workspace.openTextDocument({
        language: "json", content: JSON.stringify(report.witness, null, 2),
      });
      await vscode.window.showTextDocument(witness, {preview: false});
    }
    return report;
  }

  register("queryproof.captureBaseline", () => {
    baseline = captureSql();
    vscode.window.showInformationMessage(`QueryProof: baseline captured from ${baseline.name}.`);
  });

  register("queryproof.compare", async () => {
    if (!baseline) throw new Error("Capture baseline SQL before comparing.");
    const candidate = captureSql();
    const config = vscode.workspace.getConfiguration("queryproof", candidate.uri);
    const schema = await chooseSchema(config, candidate.uri);
    if (!schema) return undefined;
    const args = comparisonArguments(await readSchema(schema), baseline.sql, candidate.sql, {
      maxFixtures: config.get("maxFixtures", 100),
      timeoutSeconds: config.get("timeoutSeconds", 2),
      maxRowsPerTable: config.get("maxRowsPerTable", 2),
      integerDomain: config.get("integerDomain", [-1, 0, 1]),
    });
    return run("compare_sql", args, "QueryProof: comparing SQL");
  });

  register("queryproof.replay", async () => {
    const document = vscode.window.activeTextEditor?.document;
    if (!document || !["file", "untitled"].includes(document.uri.scheme)) {
      throw new Error("Open a local witness JSON document.");
    }
    return run("replay_witness", replayArguments(document.getText()), "QueryProof: replaying witness");
  });
}

module.exports = {activate};
