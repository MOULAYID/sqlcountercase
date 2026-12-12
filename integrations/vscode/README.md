# SQLCountercase for VS Code

Compare two SQL SELECTs against bounded synthetic fixtures and replay
version 1 witnesses through a local SQLCountercase MCP server. The
extension runs in desktop VS Code and requires a trusted local workspace.

Install SQLCountercase with its MCP extra. The extension looks for the
SQLCountercase executable on PATH. Set **SQLCountercase: Executable** in User
Settings to an absolute path when using a separate Python environment.

1. Select the baseline SQL, or leave the selection empty to use the whole
   editor. Run **SQLCountercase: Capture Baseline SQL**.
2. Select the candidate SQL in an editor and run **SQLCountercase: Compare SQL**.
   Choose a SQLCountercase fixture schema JSON file. The SQLCountercase Output
   channel shows the verdict and any diagnostic.
3. If there is a counterexample, the witness opens as an untitled JSON
   document. Save it if you want to keep it. Run **SQLCountercase: Replay Witness**
   with that document or another saved witness open.

Search limits and a workspace-relative schema path are available in
SQLCountercase settings. A completed search with no counterexample only
describes the fixtures checked. Replay uses the witness's recorded
SQLite version.
