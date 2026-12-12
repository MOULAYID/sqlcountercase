# SQLCountercase for VS Code

The desktop extension uses the [local MCP server](mcp.md) to compare
two SELECTs over bounded synthetic fixtures and to replay witnesses.
It launches the server over stdio when you run a comparison or replay.

## Build and install locally

From the SQLCountercase repository root, with desktop VS Code 1.100 or
later, Python 3.11 or later, and Node.js 22 or later:

```powershell
python -m pip install ".[mcp]"
npm --prefix integrations/vscode ci
New-Item -ItemType Directory -Force dist | Out-Null
$vsix = Join-Path $PWD 'dist/queryproof-vscode-0.1.0.vsix'
npm --prefix integrations/vscode run package -- --out $vsix
code --install-extension $vsix
```

In VS Code User Settings, set **SQLCountercase: Executable** to the absolute
path to the local SQLCountercase executable if it is outside VS Code's PATH.
On Windows, select `queryproof.exe` from the Python environment.
Open a trusted local workspace before running the commands.

## Compare SQL and replay a witness

1. Open a baseline SQL file. Select a single SELECT or leave the
   selection empty to use the whole editor. Run **SQLCountercase: Capture
   Baseline SQL** from the Command Palette.
2. Open or select the candidate SQL and run **SQLCountercase: Compare SQL**.
   Pick a saved fixture schema such as `examples/count_null.schema.json`.
   To try the NULL example, use `SELECT COUNT(*) FROM observations`
   as the baseline and `SELECT COUNT(value) FROM observations` as the
   candidate.
3. Inspect the SQLCountercase Output channel. When the search finds a
   counterexample, the extension opens its witness in an untitled JSON
   editor. Save the document if you want to keep it.
4. With the witness JSON document active, run **SQLCountercase: Replay
   Witness**. The report confirms both observations or describes the
   mismatch. Replay requires the SQLite version recorded in the witness.

The captured baseline is the text at the time you ran the capture command.
Recapture it after editing. Only one operation runs at a time in each
extension host. Use the progress notification to cancel a comparison or
replay. A result of **no counterexample found** means the bounded search
exhausted its fixture stream. An **inconclusive** result means a limit
interrupted the search.

## Settings

| Setting | Default | Effect |
|---|---|---|
| `queryproof.executable` | PATH | Machine-level absolute path to the executable if specified. |
| `queryproof.schemaPath` | File picker | A path relative to the candidate workspace folder, or the only workspace folder for an untitled editor. |
| `queryproof.maxFixtures` | 100 | Maximum comparisons, from 0 to 1,000. |
| `queryproof.timeoutSeconds` | 2 | Positive search timeout, up to 3 seconds. |
| `queryproof.maxRowsPerTable` | 2 | Generated row bound, from 0 to 8. |
| `queryproof.integerDomain` | `[-1,0,1]` | 1–32 distinct exact JavaScript integers. Witnesses preserve signed 64-bit cells as strings. |

The extension sends SQL, schema, and witness contents inline. It does
not send file paths to MCP. Witness files are saved only if you save
them in the editor. The MCP request caps and server worker limits still
apply. The extension is disabled in Restricted Mode.
[VS Code Workspace Trust](https://code.visualstudio.com/api/extension-guides/workspace-trust)

## Verify the extension

Run the Node tests and the VS Code test host from the repository root.
Use absolute paths to the installed SQLCountercase and VS Code executables:

```powershell
$env:QUERYPROOF_TEST_EXECUTABLE = (Get-Command queryproof).Source
$env:QUERYPROOF_TEST_VSCODE = "$env:LOCALAPPDATA/Programs/Microsoft VS Code/Code.exe"
npm --prefix integrations/vscode test
npm --prefix integrations/vscode run test:host
```

The test host uses a temporary workspace and profile. It captures two
editor selections, compares them through the installed server, opens
the witness, and replays it from the JSON editor.

To check the command guard with Workspace Trust enabled in a separate
temporary profile, run:

```powershell
$env:QUERYPROOF_TEST_RESTRICTED = '1'
npm --prefix integrations/vscode run test:host
Remove-Item Env:QUERYPROOF_TEST_RESTRICTED
```

D32 passed all eight Node tests and the packaged extension passed
comparison and replay in VS Code 1.148.0. The Restricted Mode test
confirmed that the comparison command was blocked.
