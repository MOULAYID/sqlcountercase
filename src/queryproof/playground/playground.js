"use strict";

const byId = (id) => document.getElementById(id);
const format = (value) => JSON.stringify(value, null, 2);
const MAX_COMPARE_BYTES = 256 * 1024;
const MAX_WITNESS_BYTES = 8 * 1024 * 1024;
const INT64_MIN = -(2n ** 63n);
const INT64_MAX = 2n ** 63n - 1n;
const tabs = ["compare", "replay"];
let witness = null;

const exampleSchema = {
  tables: [{
    name: "observations",
    columns: [{name: "value", type: "INTEGER", nullable: true}],
    primary_key: null,
    foreign_keys: [],
  }],
};

const verdicts = {
  COUNTEREXAMPLE_FOUND: ["Counterexample found", "warn", "The queries returned different results on this fixture."],
  NO_COUNTEREXAMPLE_FOUND: ["No counterexample found", "good", "The queries agreed on the generated fixtures. Other inputs may differ."],
  INCONCLUSIVE: ["Inconclusive", "warn", "A limit stopped the operation before it could finish."],
  CONFIRMED: ["Replay confirmed", "good", "Both recorded results were reproduced."],
  OBSERVATION_MISMATCH: ["Observation mismatch", "warn", "A recorded result differs from the replay."],
  INVALID_INPUT: ["Invalid input", "bad", "Check the comparison inputs."],
  UNSUPPORTED: ["Unsupported SQL", "bad", "The SQL is outside QueryProof’s supported SELECT fragment."],
  INVALID_WITNESS: ["Invalid witness", "bad", "Provide a version 1 witness."],
  UNSUPPORTED_VERSION: ["Unsupported witness version", "bad", "Provide a version 1 witness."],
  UNSUPPORTED_QUERY: ["Unsupported witness SQL", "bad", "The witness contains unsupported SQL."],
  ENGINE_MISMATCH: ["SQLite version mismatch", "bad", "The witness requires a different SQLite version."],
  EXECUTION_ERROR: ["Execution failed", "bad", "The local engine could not complete the operation."],
  SERVER_BUSY: ["Server busy", "warn", "Try again when another operation finishes."],
  WORKER_UNAVAILABLE: ["Worker unavailable", "bad", "The local worker could not return a result."],
  HTTP_ERROR: ["Request rejected", "bad", "The local API rejected the request."],
};

function selectTab(mode, focus = false) {
  for (const name of tabs) {
    const active = name === mode;
    const tab = byId(`${name}-tab`);
    tab.setAttribute("aria-selected", String(active));
    tab.tabIndex = active ? 0 : -1;
    byId(`${name}-panel`).hidden = !active;
    if (active && focus) tab.focus();
  }
}

for (const mode of tabs) {
  const tab = byId(`${mode}-tab`);
  tab.addEventListener("click", () => selectTab(mode));
  tab.addEventListener("keydown", (event) => {
    const targets = {
      ArrowLeft: mode === "compare" ? "replay" : "compare",
      ArrowRight: mode === "compare" ? "replay" : "compare",
      Home: "compare",
      End: "replay",
    };
    if (!Object.hasOwn(targets, event.key)) return;
    event.preventDefault();
    selectTab(targets[event.key], true);
  });
}

function setStatus(mode, title, detail, tone) {
  const status = byId(`${mode}-status`);
  status.dataset.tone = tone;
  status.querySelector("strong").textContent = title;
  status.querySelector("p").textContent = detail;
}

function revealStatus(mode) {
  if (matchMedia("(max-width: 900px)").matches && !byId(`${mode}-panel`).hidden) {
    byId(`${mode}-status`).scrollIntoView({block: "nearest"});
  }
}

function showReport(mode, report, httpStatus) {
  const presentation = Object.hasOwn(verdicts, report.verdict)
    ? verdicts[report.verdict]
    : ["Unexpected response", "bad", `HTTP ${httpStatus}`];
  const [title, tone, explanation] = presentation;
  const diagnostic = report.diagnostic ?? {};
  const side = diagnostic.side ?? report.side;
  const sideName = side === "left" ? "Baseline" : side === "right" ? "Candidate" : "";
  const message = diagnostic.message ?? report.message;
  const limit = diagnostic.limit ?? report.limit;
  const detail = [
    message ? `${sideName ? `${sideName} · ` : ""}${message}` : explanation,
    limit ? `Limit: ${limit}.` : "",
    report.mismatched_sides?.length ? `Affected sides: ${report.mismatched_sides.join(", ")}.` : "",
  ].filter(Boolean).join(" ");
  setStatus(mode, title, detail, tone);
  byId(`${mode}-details`).hidden = false;
  byId(`${mode}-json`).textContent = format(report);

  if (mode === "compare") {
    witness = report.witness ?? null;
    byId("fixtures-checked").textContent = report.fixtures_checked ?? "—";
    byId("engine-fact").hidden = !witness;
    byId("witness-summary").hidden = !witness;
    if (witness) {
      byId("engine-version").textContent = witness.engine.version;
      byId("witness-fixture").textContent = format(witness.fixture);
      byId("baseline-rows").textContent = format(witness.queries.left.expected.rows);
      byId("candidate-rows").textContent = format(witness.queries.right.expected.rows);
    }
  }
}

function integerDomain(value) {
  const tokens = value.split(",").map((part) => part.trim());
  if (tokens.length > 32 || tokens.some((token) => !/^[+-]?\d{1,19}$/.test(token))) {
    throw new Error("Enter 1 to 32 comma-separated signed 64-bit integers.");
  }
  const integers = tokens.map((token) => BigInt(token));
  if (integers.some((integer) => integer < INT64_MIN || integer > INT64_MAX)) {
    throw new Error("The integer domain exceeds the signed 64-bit range.");
  }
  if (new Set(integers).size !== integers.length) {
    throw new Error("The integer domain must contain distinct values.");
  }
  return integers.join(",");
}

function compareRequest() {
  const schema = byId("schema-json").value;
  let shape;
  try {
    shape = JSON.parse(schema);
  } catch {
    throw new Error("Enter a valid JSON fixture schema.");
  }
  if (shape === null || typeof shape !== "object" || Array.isArray(shape)) {
    throw new Error("The fixture schema must be a JSON object.");
  }
  const timeout = byId("timeout").valueAsNumber;
  if (!(timeout > 0 && timeout <= 3)) {
    throw new Error("The timeout must be greater than zero and at most 3 seconds.");
  }
  const fields = JSON.stringify({
    left: byId("left-sql").value,
    right: byId("right-sql").value,
    max_fixtures: byId("max-fixtures").valueAsNumber,
    timeout_seconds: timeout,
    max_rows_per_table: byId("max-rows").valueAsNumber,
  });
  const domain = integerDomain(byId("integer-domain").value);
  // Forward schema JSON unchanged and keep the integer domain exact above Number.MAX_SAFE_INTEGER.
  return `${fields.slice(0, -1)},"schema":${schema},"integer_domain":[${domain}]}`;
}

async function submit(mode, buildBody) {
  const button = byId(`run-${mode}`);
  if (button.disabled) return;
  byId(`${mode}-details`).hidden = true;
  if (mode === "compare") witness = null;
  let body;
  try {
    body = buildBody();
    const maximum = mode === "compare" ? MAX_COMPARE_BYTES : MAX_WITNESS_BYTES;
    if (new Blob([body]).size > maximum) {
      throw new Error(mode === "compare" ? "The comparison exceeds 256 KiB." : "The witness exceeds 8 MiB.");
    }
  } catch (error) {
    setStatus(mode, "Invalid input", error.message, "bad");
    revealStatus(mode);
    return;
  }
  const isCompare = mode === "compare";
  button.disabled = true;
  if (!isCompare) byId("use-witness").disabled = true;
  button.textContent = isCompare ? "Comparing…" : "Replaying…";
  setStatus(mode, "Running", "Waiting for the local worker.", "notice");
  try {
    const response = await fetch(`/v1/${mode}`, {
      method: "POST",
      headers: {"Content-Type": "application/json"},
      body,
      credentials: "same-origin",
      redirect: "error",
    });
    const report = await response.json();
    if (report === null || typeof report.verdict !== "string") {
      throw new Error("Missing API verdict");
    }
    showReport(mode, report, response.status);
  } catch {
    setStatus(mode, "Could not reach the local API", "Check that QueryProof is still serving, then retry.", "bad");
  } finally {
    button.disabled = false;
    if (!isCompare) byId("use-witness").disabled = false;
    button.textContent = isCompare ? "Run comparison" : "Run replay";
    revealStatus(mode);
  }
}

function loadExample() {
  byId("left-sql").value = "SELECT COUNT(*)\nFROM observations";
  byId("right-sql").value = "SELECT COUNT(value)\nFROM observations";
  byId("schema-json").value = format(exampleSchema);
  byId("max-fixtures").value = "100";
  byId("timeout").value = "2";
  byId("max-rows").value = "2";
  byId("integer-domain").value = "-1, 0, 1";
}

byId("load-example").addEventListener("click", loadExample);
loadExample();

byId("compare-form").addEventListener("submit", (event) => {
  event.preventDefault();
  submit("compare", compareRequest);
});
byId("replay-form").addEventListener("submit", (event) => {
  event.preventDefault();
  submit("replay", () => byId("witness-json").value);
});

byId("download-witness").addEventListener("click", () => {
  if (!witness) return;
  const url = URL.createObjectURL(new Blob([JSON.stringify(witness)], {type: "application/json"}));
  const link = document.createElement("a");
  link.href = url;
  link.download = "queryproof.witness.json";
  link.click();
  setTimeout(() => URL.revokeObjectURL(url), 1000);
});

byId("use-witness").addEventListener("click", () => {
  if (!witness) return;
  const formatted = format(witness);
  byId("witness-json").value = new Blob([formatted]).size > MAX_WITNESS_BYTES
    ? JSON.stringify(witness)
    : formatted;
  selectTab("replay", true);
  byId("replay-form").requestSubmit();
});

const witnessFile = byId("witness-file");
byId("open-witness").addEventListener("click", () => witnessFile.click());
witnessFile.addEventListener("change", async () => {
  const [file] = witnessFile.files;
  witnessFile.value = "";
  if (!file) return;
  byId("replay-details").hidden = true;
  if (file.size > MAX_WITNESS_BYTES) {
    setStatus("replay", "Witness file exceeds 8 MiB", "Choose a smaller version 1 witness file.", "bad");
    return;
  }
  try {
    byId("witness-json").value = new TextDecoder("utf-8", {fatal: true}).decode(await file.arrayBuffer());
    setStatus("replay", "Witness loaded", "Run replay to check the recorded results.", "notice");
  } catch {
    setStatus("replay", "Could not read the witness file", "Open the file again or paste its JSON.", "bad");
  }
});
