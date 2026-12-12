"use strict";

const fs = require("node:fs/promises");
const {execFile} = require("node:child_process");
const os = require("node:os");
const path = require("node:path");
const {promisify} = require("node:util");
const {runTests} = require("@vscode/test-electron");

async function main() {
  const executable = process.env.QUERYPROOF_TEST_EXECUTABLE;
  const vscode = process.env.QUERYPROOF_TEST_VSCODE;
  if (!executable || !path.isAbsolute(executable) || !vscode || !path.isAbsolute(vscode)) {
    throw new Error("Set QUERYPROOF_TEST_EXECUTABLE and QUERYPROOF_TEST_VSCODE to absolute executable paths.");
  }
  const temp = await fs.realpath(os.tmpdir());
  const root = await fs.mkdtemp(path.join(temp, "queryproof-vscode-"));
  const workspace = path.join(root, "workspace");
  const profile = path.join(root, "profile");
  const restricted = process.env.QUERYPROOF_TEST_RESTRICTED === "1";
  try {
    await fs.mkdir(workspace);
    await fs.mkdir(path.join(profile, "User"), {recursive: true});
    await fs.writeFile(path.join(profile, "User", "settings.json"), JSON.stringify({
      "security.workspace.trust.enabled": true,
      "security.workspace.trust.startupPrompt": "never",
      "workbench.startupEditor": "none",
      "telemetry.telemetryLevel": "off",
    }));
    await fs.copyFile(path.resolve(__dirname, "../../../examples/count_null.schema.json"),
      path.join(workspace, "schema.json"));
    const extensionDevelopmentPath = process.env.QUERYPROOF_TEST_EXTENSION_PATH ?? path.resolve(__dirname, "..");
    const extensionTestsPath = path.join(__dirname, "extension-host.cjs");
    const extensionTestsEnv = {
      QUERYPROOF_TEST_EXECUTABLE: executable, QUERYPROOF_TEST_RESTRICTED: restricted ? "1" : "0",
    };
    const launchArgs = [
      workspace, "--disable-gpu", "--disable-extensions", "--disable-telemetry",
      "--disable-updates", "--skip-welcome", "--skip-release-notes",
      "--user-data-dir", profile, "--extensions-dir", path.join(root, "extensions"),
    ];
    if (restricted) {
      // test-electron always disables Workspace Trust, so launch this profile directly.
      const {stdout} = await promisify(execFile)(vscode, [
        ...launchArgs, `--extensionDevelopmentPath=${extensionDevelopmentPath}`,
        `--extensionTestsPath=${extensionTestsPath}`,
      ], {env: {...process.env, ...extensionTestsEnv}, timeout: 60000, windowsHide: true});
      process.stdout.write(stdout);
    } else {
      await runTests({
        vscodeExecutablePath: vscode, extensionDevelopmentPath, extensionTestsPath, extensionTestsEnv,
        launchArgs,
      });
    }
  } finally {
    if (path.dirname(root) === temp && path.basename(root).startsWith("queryproof-vscode-")) {
      await fs.rm(root, {recursive: true, force: true, maxRetries: 3});
    }
  }
}

main().catch((error) => {
  console.error(error);
  process.exitCode = 1;
});
