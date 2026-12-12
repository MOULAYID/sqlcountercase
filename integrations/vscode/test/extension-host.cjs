"use strict";

const assert = require("node:assert/strict");
const vscode = require("vscode");

async function openSelectedSql(sql) {
  const document = await vscode.workspace.openTextDocument({language: "sql", content: `-- Example\n${sql}`});
  const editor = await vscode.window.showTextDocument(document);
  editor.selection = new vscode.Selection(1, 0, 1, sql.length);
}

async function run() {
  const extension = vscode.extensions.getExtension("queryproof.queryproof");
  assert.ok(extension);
  const restricted = process.env.QUERYPROOF_TEST_RESTRICTED === "1";
  assert.equal(vscode.workspace.isTrusted, !restricted);
  const config = vscode.workspace.getConfiguration("queryproof");
  await config.update("executable", process.env.QUERYPROOF_TEST_EXECUTABLE, vscode.ConfigurationTarget.Global);
  await config.update("schemaPath", "schema.json", vscode.ConfigurationTarget.Workspace);

  await openSelectedSql("SELECT COUNT(*) FROM observations");
  await vscode.commands.executeCommand("queryproof.captureBaseline");
  await openSelectedSql("SELECT COUNT(value) FROM observations");
  const report = await vscode.commands.executeCommand("queryproof.compare");
  if (restricted) {
    assert.equal(report, undefined);
    assert.equal(vscode.window.activeTextEditor?.document.languageId, "sql");
    console.log("VS Code Restricted Mode blocked the QueryProof command.");
    return;
  }
  assert.equal(report?.verdict, "COUNTEREXAMPLE_FOUND");
  assert.deepEqual(report.witness.fixture, {observations: [[null]]});
  const editor = vscode.window.activeTextEditor;
  assert.equal(editor?.document.uri.scheme, "untitled");
  assert.deepEqual(JSON.parse(editor.document.getText()), report.witness);

  const replay = await vscode.commands.executeCommand("queryproof.replay");
  assert.equal(replay?.verdict, "CONFIRMED");
  console.log("VS Code extension host comparison and replay passed.");
}

module.exports = {run};
