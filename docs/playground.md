# Local browser playground

Install SQLCountercase and start the same server used by the
[isolated API](api.md):

```powershell
python -m pip install .
sqlcountercase serve --port 8765
```

Open [the local playground](http://127.0.0.1:8765/) in a browser.
The installed package serves the page, styles, and script. The page
sends comparison and replay requests to the server's own origin
and uses its isolated workers.

## Compare SQL

The page starts with a NULL example comparing `COUNT(*)` and
`COUNT(value)`. Select **Run comparison** to see a single-row
fixture where the counts differ. **Load NULL example** restores
the sample SQL, schema, and search limits.

Replace the baseline and candidate SQL and edit the typed fixture
schema for your regression check. The
[SELECT fragment](../FORMAL_SPECIFICATION.md) and
[API limits](api.md) apply. The integer domain supports the full
signed 64-bit range. Review the verdict and the number of fixtures
checked. A completed search with no counterexample describes only
the fixtures examined. An inconclusive result means a limit stopped
the check.

## Replay a witness

When a comparison finds a counterexample, use **Replay this witness**
to run replay immediately, or **Download witness** to save the
standalone version 1 JSON. From the **Replay** tab, open a saved file
or paste the JSON, then select **Run replay**. The report shows whether
both recorded results reproduced and identifies any mismatch.
Replay requires the SQLite version recorded in the witness.

The playground keeps editor contents in the current page. Reloading
resets them, so save any witness you want to keep. The server binds to
loopback and serves the bundled assets without third-party scripts or
styles. It is intended for local use with synthetic fixtures.

## Smoke test in Chromium

With the server running, use Node.js and an installed Chromium browser.
For example, run the following from the repository root in PowerShell,
adjusting the browser path if needed:

```powershell
npm install --prefix .venv/d30-browser playwright-core@1.66.0
$env:NODE_PATH = (Resolve-Path .venv/d30-browser/node_modules).Path
$env:QUERYPROOF_BROWSER_PATH = 'C:/Program Files/Google/Chrome/Application/chrome.exe'
node tests/playground_browser.cjs
```

Set `QUERYPROOF_PLAYGROUND_URL` if you use a different local port.

## Verification

The full suite passed 610 tests, including live PostgreSQL parity.
The browser smoke test ran against a clean wheel installation in
Chromium 158 and verified witness download, file import, replay, a
replay mismatch, an interrupted search, validation errors, exact
signed 64-bit inputs, and a narrow viewport.
