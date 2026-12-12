"use strict";

const assert = require("node:assert/strict");
const {mkdir, readFile} = require("node:fs/promises");
const {join} = require("node:path");
const {chromium} = require("playwright-core");

async function main() {
  const browser = await chromium.launch({executablePath: process.env.QUERYPROOF_BROWSER_PATH});
  try {
    const url = process.env.QUERYPROOF_PLAYGROUND_URL ?? "http://127.0.0.1:8765/";
    const screenshotDir = process.env.QUERYPROOF_SCREENSHOT_DIR;
    if (screenshotDir) await mkdir(screenshotDir, {recursive: true});
    const page = await browser.newPage({viewport: {width: 1440, height: 900}, acceptDownloads: true});
    const errors = [];
    page.on("pageerror", (error) => errors.push(error.message));
    await page.goto(url);
    await page.getByRole("heading", {name: "Compare SQL queries"}).waitFor();
    if (screenshotDir) await page.screenshot({path: join(screenshotDir, "compare.png")});

    const compare = () => page.getByRole("button", {name: "Run comparison"}).click();
    const displayed = (message) => page.getByText(message, {exact: true}).waitFor();
    await compare();
    await displayed("Counterexample found");
    const [download] = await Promise.all([
      page.waitForEvent("download"),
      page.getByRole("button", {name: "Download witness"}).click(),
    ]);
    assert.equal(download.suggestedFilename(), "queryproof.witness.json");
    const downloaded = await download.path();
    const witness = JSON.parse(await readFile(downloaded, "utf8"));
    assert.deepEqual(witness.fixture, {observations: [[null]]});
    assert.deepEqual(witness.queries.left.expected.rows, [["1"]]);
    assert.deepEqual(witness.queries.right.expected.rows, [["0"]]);
    if (screenshotDir) await page.screenshot({path: join(screenshotDir, "witness.png")});

    await page.getByRole("button", {name: "Replay this witness"}).click();
    await displayed("Replay confirmed");
    const [chooser] = await Promise.all([
      page.waitForEvent("filechooser"),
      page.getByRole("button", {name: "Open witness file"}).click(),
    ]);
    await chooser.setFiles(downloaded);
    await displayed("Witness loaded");
    await page.getByRole("button", {name: "Run replay"}).click();
    await displayed("Replay confirmed");

    witness.queries.right.expected.rows = [["7"]];
    await page.getByRole("textbox", {name: "Witness JSON", exact: true}).fill(JSON.stringify(witness));
    await page.getByRole("button", {name: "Run replay"}).click();
    await displayed("Observation mismatch");
    await page.getByRole("tab", {name: "Replay"}).press("Home");
    await page.getByRole("heading", {name: "Compare SQL queries"}).waitFor();
    await page.getByLabel("Maximum fixtures").fill("1");
    await compare();
    await displayed("Inconclusive");
    await page.getByText(/Limit: max_fixtures/).waitFor();

    await page.getByRole("button", {name: "Load NULL example"}).click();
    await page.getByLabel("Baseline", {exact: true}).fill(
      "SELECT value FROM observations WHERE value = 9223372036854775807"
    );
    await page.getByLabel("Candidate", {exact: true}).fill("SELECT value FROM observations WHERE value = 0");
    await page.getByLabel("Integer domain").fill("9223372036854775807");
    await compare();
    await displayed("Counterexample found");
    assert.deepEqual(JSON.parse(await page.locator("#witness-fixture").textContent()), {
      observations: [["9223372036854775807"]],
    });

    await page.getByLabel("Candidate", {exact: true}).fill("DELETE FROM observations");
    await compare();
    await displayed("Unsupported SQL");
    await page.getByRole("textbox", {name: "Fixture schema", exact: true}).fill("{");
    await compare();
    await displayed("Invalid input");

    await page.setViewportSize({width: 390, height: 844});
    await page.getByRole("button", {name: "Load NULL example"}).click();
    await compare();
    await displayed("Counterexample found");
    assert.equal(await page.evaluate(() => document.documentElement.scrollWidth <= innerWidth), true);
    if (screenshotDir) await page.screenshot({path: join(screenshotDir, "mobile.png"), fullPage: true});
    assert.deepEqual(errors, []);
    console.log(`Browser playground flow passed on Chromium ${browser.version()}.`);
  } finally {
    await browser.close();
  }
}

main().catch((error) => {
  console.error(error);
  process.exitCode = 1;
});
