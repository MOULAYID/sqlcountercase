# QueryProof for VS Code

Compare two SQL SELECTs against bounded synthetic fixtures and replay
version 1 witnesses through a local QueryProof MCP server. The
extension runs in desktop VS Code and requires a trusted local workspace.

Install QueryProof with its MCP extra. The extension looks for the
QueryProof executable on PATH. Set **QueryProof: Executable** in User
Settings to an absolute path when using a separate Python environment.

1. Select the baseline SQL, or leave the selection empty to use the whole
   editor. Run **QueryProof: Capture Baseline SQL**.
2. Select the candidate SQL in an editor and run **QueryProof: Compare SQL**.
   Choose a QueryProof fixture schema JSON file. The QueryProof Output
   channel shows the verdict and any diagnostic.
3. If there is a counterexample, the witness opens as an untitled JSON
   document. Save it if you want to keep it. Run **QueryProof: Replay Witness**
   with that document or another saved witness open.

Search limits and a workspace-relative schema path are available in
QueryProof settings. A completed search with no counterexample only
describes the fixtures checked. Replay uses the witness's recorded
SQLite version.
