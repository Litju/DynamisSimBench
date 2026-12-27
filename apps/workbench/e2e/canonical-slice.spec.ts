import { expect } from "@playwright/test";
import { appendFile } from "node:fs/promises";
import path from "node:path";

import { runHarness, test as baseTest, type Harness } from "./support/fixtures";
import { createWorkspaceFixture } from "./support/sidecar";

// The RES-569 first canonical slice through the real secured sidecar and the production React
// route tree: a sealed native execution and its derived canonical bundle are read back from the
// workspace's evidence root by the Evidence folio, with the accessible table alternative and
// explicit unit, frame, sign, time and transform provenance.

const test = baseTest.extend<{ canonicalHarness: Harness }>({
  canonicalHarness: async ({ page, network }, use) => {
    void network;
    await runHarness(page, use, {
      createWorkspace: () => createWorkspaceFixture({ canonicalSlice: true }),
    });
  },
});

test("the Evidence folio reads the sealed canonical slice with its accessible trace and provenance", async ({
  page,
  canonicalHarness,
  network,
}) => {
  test.setTimeout(180_000);
  const runId = canonicalHarness.workspace.runId;
  if (runId === null) {
    throw new Error("the canonical fixture did not publish its sealed run id");
  }
  const failures: string[] = [];
  page.on("pageerror", (error) => failures.push(String(error)));
  page.on("console", (message) => {
    if (message.type() === "error") failures.push(message.text());
  });
  const requested: string[] = [];
  page.on("request", (request) => {
    const url = new URL(request.url());
    if (url.pathname.startsWith("/api/v1/workspaces/")) requested.push(url.pathname);
  });

  await page.setViewportSize({ width: 1600, height: 1000 });
  await page.getByLabel("Source root").fill(canonicalHarness.workspace.sourceRoot);
  await page.getByLabel("Evidence root").fill(canonicalHarness.workspace.evidenceRoot);
  await page.getByRole("button", { name: "Open workspace", exact: true }).click();
  await page.waitForURL(/\/workspace\/[A-Za-z0-9_-]+$/);
  const workspaceId = new URL(page.url()).pathname.split("/").pop() ?? "";
  await expect(
    page.getByRole("listbox", { name: "Workspace artifacts" }).getByRole("option").first(),
  ).toBeVisible();

  await page.getByRole("link", { name: "Open in the laboratory", exact: true }).click();
  await page.waitForURL(/\/laboratory\?workspace=/);
  await expect(page.getByRole("heading", { name: "Biomechanics Laboratory", exact: true })).toBeVisible({
    timeout: 30_000,
  });
  await expect(page.getByTestId("stage-hud")).toBeVisible();

  const folios = page.getByRole("navigation", { name: "Folios" });
  await folios.getByRole("button", { name: /Evidence/ }).click();
  const selector = page.getByLabel("Evidence of");
  await expect(selector).toBeVisible();
  await expect(selector.locator(`option[value="${runId}"]`)).toHaveCount(1);
  await selector.selectOption(runId);

  await expect(page.locator(".lab-run-evidence")).toHaveAttribute("data-status", "verified", {
    timeout: 30_000,
  });
  await expect.poll(() => requested).toContain(`/api/v1/workspaces/${workspaceId}/runs`);
  await expect
    .poll(() => requested)
    .toContain(`/api/v1/workspaces/${workspaceId}/runs/${runId}/evidence`);
  await expect(page.getByRole("heading", { name: new RegExp(`Run ${runId}`) })).toBeVisible();
  await expect(
    page.getByText("Verified — both seals, the provenance chain and the canonical series check out"),
  ).toBeVisible();
  await expect(page.getByTestId("run-check-tally")).toHaveText(
    "verification 3 of 3 pass · benchmark metrics 0 pass · 0 fail",
  );

  const chain = page.locator("section", {
    has: page.getByRole("heading", { name: "Chain of provenance", exact: true }),
  });
  await expect(chain).toContainText("Source documents");
  await expect(chain).toContainText("benchmark db.squat.back-squat@1.0.0");
  await expect(chain).toContainText("Execution bundle (native)");
  await expect(chain).toContainText("Canonical series");
  await expect(chain).toContainText("dynamisbench.mujoco.squat");

  const verification = page.getByRole("table", { name: "Independent verification" });
  await expect(verification.locator("tbody tr")).toHaveCount(3);
  await expect(verification.locator("tbody tr[data-status='pass']")).toHaveCount(3);
  await expect(verification).toContainText("Exact 10 ms sample grid");
  await expect(verification).toContainText("Sealed canonical table reads back identically");
  await expect(verification).toContainText("Left knee flexion against raw MuJoCo qpos");

  const metrics = page.getByRole("table", { name: "Benchmark metrics" });
  await expect(metrics.locator("tbody tr")).toHaveCount(1);
  await expect(metrics.locator("tbody tr[data-status='not_evaluated']")).toHaveCount(1);
  await expect(metrics.locator("td.lab-check-status")).toHaveText("REP.");
  await expect(metrics).toContainText("Deepest knee flexion");
  await expect(metrics).toContainText("q.squat.knee-flexion-left");

  const adapterChecks = page.getByRole("table", { name: "Adapter checks" });
  await expect(adapterChecks.locator("tr[data-criterion='momentum']")).toHaveAttribute(
    "data-status",
    "pass",
  );

  await expect(
    page.locator('section[aria-label="Execution bundle"]').locator(".lab-bundle-state"),
  ).toHaveText("seal verifies");
  await expect(
    page.locator('section[aria-label="Derived bundle"]').locator(".lab-bundle-state"),
  ).toHaveText("seal verifies");

  const trace = page.locator("section", {
    has: page.getByRole("heading", { name: "Canonical trace", exact: true }),
  });
  await expect(trace).toBeVisible();
  await expect(trace).toContainText("q.squat.knee-flexion-left @ 1.0.0");
  await expect(trace).toContainText("Left knee flexion");
  await expect(trace).toContainText("joint-hinge");
  await expect(trace).toContainText(/anatomical direction on both sides: flexion/);
  await expect(trace).toContainText("uniform · relative_to_start");
  await expect(trace).toContainText("identity@1.0.0 ← joint.knee_flexion_l.angle");
  await expect(trace).toContainText("551 samples");
  await expect(trace).toContainText(
    "Only q.squat.knee-flexion-left is normalized in this RES-569 slice",
  );
  await expect(trace).toContainText("First RES-569 native-to-canonical research slice");

  await expect(page.locator(".lab-workspace-source")).toContainText(runId);
  await expect(page.getByLabel("Evidence context")).toContainText(runId);
  await expect(page.locator(".lab-ribbon")).toHaveCount(0);
  await expect(trace.locator(".lab-plot-legend")).toContainText(runId);
  await expect(trace.locator(".lab-plot-curves path")).toHaveCount(1);
  await expect(trace.locator(".lab-plot-playhead")).toHaveCount(0);
  const table = page.getByRole("table", { name: "Canonical trace" });
  await expect(table.getByRole("columnheader", { name: "t (s)" })).toBeVisible();
  await expect(
    table.getByRole("columnheader", { name: "q.squat.knee-flexion-left (1)" }),
  ).toBeVisible();
  await expect(table.locator("tbody tr")).toHaveCount(551);
  await expect(table.locator("tbody tr").first().locator("td")).toHaveText(["0.00", "0.450"]);
  const finalValue = (0.45 + 0.28 * Math.sin(0.55 * 5.5) + 0.05 * 5.5).toFixed(3);
  await expect(table.locator("tbody tr").last().locator("td")).toHaveText(["5.50", finalValue]);

  expect(await page.content()).not.toContain(canonicalHarness.sidecar.credential);
  expect(await page.content()).not.toContain(canonicalHarness.workspace.sourceRoot);
  expect(await page.content()).not.toContain(canonicalHarness.workspace.evidenceRoot);
  expect(network.offenses).toEqual([]);
  expect(failures).toEqual([]);

  // Tampered canonical payload: the same read path refuses to present a result.
  const derivedSeries = path.join(
    canonicalHarness.workspace.evidenceRoot,
    "runs",
    `${runId}-derived`,
    "canonical",
    "series.parquet",
  );
  await appendFile(derivedSeries, "tampered");
  await selector.selectOption("");
  await expect(page.getByRole("heading", { name: "Canonical trace", exact: true })).toHaveCount(0);
  // Hold only the outgoing re-read. A cached verdict cannot certify the changed bytes.
  let release!: () => void;
  const waitForRelease = new Promise<void>((resolve) => { release = resolve; });
  await page.route(`**/runs/${runId}/evidence`, async (route) => {
    await waitForRelease;
    await route.continue();
  }, { times: 1 });
  try {
    await selector.selectOption(runId);
    await expect(page.getByText(/re-verifying .* from its seals/)).toBeVisible();
    await expect(page.locator(".lab-verdict, .lab-trace")).toHaveCount(0);
  } finally {
    release();
  }
  await expect(page.locator(".lab-run-evidence")).toHaveAttribute("data-status", "rejected", {
    timeout: 30_000,
  });
  await expect(
    page.getByText("Rejected — the sealed evidence does not verify; nothing of it is shown as data"),
  ).toBeVisible();
  await expect(page.getByRole("table", { name: "Canonical trace" })).toHaveCount(0);
  await expect(page.getByRole("table", { name: "Independent verification" })).toHaveCount(0);
  await expect(page.getByText("No provenance could be read from this run's derived bundle.")).toBeVisible();
  await expect(
    page.locator('section[aria-label="Derived bundle"]').locator(".lab-bundle-state"),
  ).toHaveText("does not verify");
  expect(network.offenses).toEqual([]);
});

test("the Study & Runs folio reopens a verified run and verifies evidence before replay", async ({
  page,
  canonicalHarness,
  network,
}) => {
  test.setTimeout(180_000);
  const runId = canonicalHarness.workspace.runId;
  if (runId === null) {
    throw new Error("the canonical fixture did not publish its sealed run id");
  }
  const failures: string[] = [];
  page.on("pageerror", (error) => failures.push(String(error)));
  page.on("console", (message) => {
    if (message.type() === "error") failures.push(message.text());
  });
  const requested: string[] = [];
  page.on("request", (request) => {
    const url = new URL(request.url());
    if (url.pathname.startsWith("/api/v1/workspaces/")) requested.push(url.pathname);
  });

  await page.setViewportSize({ width: 1600, height: 1000 });
  await page.getByLabel("Source root").fill(canonicalHarness.workspace.sourceRoot);
  await page.getByLabel("Evidence root").fill(canonicalHarness.workspace.evidenceRoot);
  await page.getByRole("button", { name: "Open workspace", exact: true }).click();
  await page.waitForURL(/\/workspace\/[A-Za-z0-9_-]+$/);
  const workspaceId = new URL(page.url()).pathname.split("/").pop() ?? "";
  await expect(
    page.getByRole("listbox", { name: "Workspace artifacts" }).getByRole("option").first(),
  ).toBeVisible();
  await page.getByRole("link", { name: "Open in the laboratory", exact: true }).click();
  await page.waitForURL(/\/laboratory\?workspace=/);
  await expect(page.getByRole("heading", { name: "Biomechanics Laboratory", exact: true })).toBeVisible({
    timeout: 30_000,
  });

  const folios = page.getByRole("navigation", { name: "Folios" });
  await folios.getByRole("button", { name: /Study & Runs/ }).click();
  await expect(page.getByRole("heading", { name: "Study & model", exact: true })).toBeVisible({
    timeout: 30_000,
  });
  await expect(page.getByLabel("Study", { exact: true })).toHaveValue("st.squat.configuration");
  const runs = page.getByRole("table", { name: "Runs" });
  await page.setViewportSize({ width: 600, height: 900 });
  await expect(runs).toBeVisible();
  const register = page.locator(".lab-runs-card");
  await register.scrollIntoViewIfNeeded();
  await expect(runs.getByRole("button", { name: "Play " + runId })).toBeInViewport();
  expect(await register.evaluate(el => el.clientHeight)).toBeGreaterThan(150);
  expect(await page.locator(".lab-study").evaluate(el => el.scrollWidth - el.clientWidth)).toBeLessThanOrEqual(1);
  await page.setViewportSize({ width: 1600, height: 1000 });
  await expect(runs.locator('tr[data-status="verified"]')).toContainText(runId);

  const play = page.getByRole("button", { name: `Play ${runId}` });
  await expect(play).toBeEnabled();
  await play.click();
  await expect(page.getByTestId("stage-hud")).toBeVisible({ timeout: 30_000 });
  const provenance = page.getByLabel("Provenance", { exact: true });
  await expect(provenance).toHaveAttribute("data-source", "run");
  await expect(provenance).toContainText("551 frames @ 100 Hz");
  await expect(provenance).toContainText("execution and derived bundles re-verified on read");
  await expect
    .poll(() => requested)
    .toContain(`/api/v1/workspaces/${workspaceId}/runs/${runId}/recording`);
  await expect
    .poll(() => requested)
    .toContain(`/api/v1/workspaces/${workspaceId}/runs/${runId}/model`);
  await expect
    .poll(() => requested)
    .toContain(`/api/v1/workspaces/${workspaceId}/runs/${runId}/frames/pose`);

  await folios.getByRole("button", { name: /Evidence/ }).click();
  const trace = page.locator("section", {
    has: page.getByRole("heading", { name: "Canonical trace", exact: true }),
  });
  await expect(trace).toBeVisible({ timeout: 30_000 });
  await expect(trace).toContainText("q.squat.knee-flexion-left @ 1.0.0");
  await expect(page.getByRole("table", { name: "Canonical trace" }).locator("tbody tr")).toHaveCount(
    551,
  );

  expect(await page.content()).not.toContain(canonicalHarness.sidecar.credential);
  expect(await page.content()).not.toContain(canonicalHarness.workspace.sourceRoot);
  expect(await page.content()).not.toContain(canonicalHarness.workspace.evidenceRoot);
  expect(network.offenses).toEqual([]);
  expect(failures).toEqual([]);
});
