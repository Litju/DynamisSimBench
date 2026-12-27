import { expect, type Page } from "@playwright/test";
import { mkdir, readFile } from "node:fs/promises";
import path from "node:path";

import { test } from "./support/fixtures";

// The biomechanics laboratory against a real secured sidecar: the production route tree reads
// the packaged dataset over HTTP (JSON read models and Arrow frame streams), draws it with
// WebGL, and is driven the way a person drives it. Only the Tauri IPC bootstrap is substituted.

/** The nominal repetition's trajectory hash, as the Python squat qualification pins it. */
const NOMINAL_TRAJECTORY = "d3b4edafc090";
const ABLATION_TRAJECTORY = "6d34a139189a";

async function openLaboratory(page: Page): Promise<void> {
  await page.getByRole("link", { name: "Laboratory", exact: true }).click();
  await page.waitForURL(/\/laboratory$/);
  await expect(page.getByRole("heading", { name: "Biomechanics Laboratory", exact: true })).toBeVisible({
    timeout: 30_000,
  });
  await expect(page.getByTestId("stage-hud")).toBeVisible();
}

async function playbackTime(page: Page): Promise<number> {
  return Number(await page.getByTestId("playback-time").textContent());
}

test("the laboratory reads, plays, seeks, selects and turns its folios over the real API", async ({
  page,
  harness,
  network,
}) => {
  // A software WebGL renderer redraws slowly after each viewport change.
  test.setTimeout(180_000);
  const failures: string[] = [];
  page.on("pageerror", (error) => failures.push(String(error)));
  page.on("console", (message) => {
    if (message.type() === "error") failures.push(message.text());
  });
  const laboratoryRequests: { url: string; accept: string | undefined }[] = [];
  page.on("request", (request) => {
    if (request.url().includes("/api/v1/laboratory")) {
      laboratoryRequests.push({ url: new URL(request.url()).pathname, accept: request.headers().accept });
    }
  });

  await page.setViewportSize({ width: 1600, height: 1000 });
  await openLaboratory(page);

  // The dataset came over HTTP: JSON read models and three Arrow frame streams.
  await expect.poll(() => laboratoryRequests.length).toBeGreaterThanOrEqual(6);
  const paths = laboratoryRequests.map((request) => request.url);
  for (const expected of [
    "/api/v1/laboratory",
    "/api/v1/laboratory/model",
    "/api/v1/laboratory/recordings/repetition",
    "/api/v1/laboratory/recordings/repetition/frames/pose",
    "/api/v1/laboratory/recordings/repetition/frames/kinematics",
    "/api/v1/laboratory/recordings/repetition/frames/kinetics",
  ]) {
    expect(paths).toContain(expected);
  }
  expect(
    laboratoryRequests.filter((request) => request.url.includes("/frames/")).every(
      (request) => request.accept === "application/vnd.apache.arrow.stream",
    ),
  ).toBe(true);

  // Provenance: the recording on show is the qualified physics, and says what it is not.
  const provenance = page.getByLabel("Provenance", { exact: true });
  const details = provenance.getByRole("button", { name: "Provenance details" });
  await details.press("Enter");
  await expect(provenance.getByText(NOMINAL_TRAJECTORY)).toBeVisible();
  await expect(provenance).toContainText(NOMINAL_TRAJECTORY);
  await expect(provenance).toContainText(/not sealed DynamisSimBench evidence/i);

  await page.keyboard.press("Escape");
  await expect(details).toBeFocused();
  await expect(details).toHaveAttribute("aria-expanded", "false");
  await page.keyboard.press("ArrowRight");
  await expect(page.getByTestId("playback-frame")).toHaveText("2");
  await page.keyboard.press("Home");
  await expect(page.getByTestId("playback-frame")).toHaveText("1");

  // The stage is drawn with WebGL2 where the browser provides it (a drawn scene compresses far
  // worse than an empty canvas); a host without WebGL2 gets the stated fallback instead.
  const renderer = await page.locator("[data-webgl]").getAttribute("data-webgl");
  if (renderer === "webgl2") {
    await expect(page.locator('[data-webgl="webgl2"] canvas')).toBeVisible();
    const stagePixels = await page.locator('[data-webgl="webgl2"] canvas').screenshot();
    expect(stagePixels.byteLength).toBeGreaterThan(20_000);
    // The athlete is drawn as the anatomical figure derived from the model (a pinned asset read
    // over HTTP), and the model's own segment geometry is one click away.
    const stage = page.getByRole("region", { name: "Stage" });
    await expect(stage).toHaveAttribute("data-figure", "anatomical", { timeout: 30_000 });
    expect(laboratoryRequests.map((request) => request.url)).toContain("/api/v1/laboratory/figure");
    await stage.getByRole("button", { name: /View ·/ }).click();
    const projection = stage.getByRole("button", { name: "Orthographic" });
    await projection.click();
    await expect(projection).toHaveAttribute("aria-pressed", "true");
    const imageEvent = page.waitForEvent("download");
    await stage.getByRole("button", { name: "Save PNG" }).click();
    const image = await imageEvent;
    expect(await image.failure()).toBeNull();
    const parallelPng = await readFile(await image.path());
    const signature = Buffer.from([137, 80, 78, 71, 13, 10, 26, 10]);
    expect(parallelPng.subarray(0, 8)).toEqual(signature);
    await image.delete();
    await projection.click();
    await expect(projection).toHaveAttribute("aria-pressed", "false");
    const perspectiveEvent = page.waitForEvent("download");
    await stage.getByRole("button", { name: "Save PNG" }).click();
    const perspective = await perspectiveEvent;
    const perspectivePng = await readFile(await perspective.path());
    expect(perspectivePng.subarray(0, 8)).toEqual(signature);
    expect(perspectivePng.equals(parallelPng)).toBe(false);
    await perspective.delete();
    const figure = page.getByRole("group", { name: "Figure" });
    await figure.getByRole("button", { name: "Scientific" }).click();
    await expect(stage).toHaveAttribute("data-figure", "scientific");
    await figure.getByRole("button", { name: "Anatomical" }).click();
    await expect(stage).toHaveAttribute("data-figure", "anatomical");
  } else {
    await expect(page.getByText("Stage unavailable")).toBeVisible();
    test.info().annotations.push({ type: "webgl", description: "this browser provides no WebGL2" });
  }

  await page.getByRole("button", { name: "All labels" }).click();
  // One clock, from the keyboard.
  await page.locator("body").click({ position: { x: 5, y: 5 } });
  await page.keyboard.press("ArrowRight");
  await page.keyboard.press("ArrowRight");
  await expect(page.getByTestId("playback-frame")).toHaveText("3");
  await page.keyboard.press("]");
  await expect(page.getByTestId("playback-time")).toHaveText("1.000");
  await expect(page.getByTestId("stage-hud")).toContainText(/descent/i);

  // Seek by clicking the kinematics plot at the bottom of the squat.
  const plot = page.getByRole("img", { name: /Kinematics — joint angles/ });
  const box = await plot.boundingBox();
  if (box === null) throw new Error("the kinematics plot has no box");
  const duration = 5.5;
  await plot.click({ position: { x: 40 + (2.7 / duration) * (box.width - 52), y: box.height / 2 } });
  await expect.poll(() => playbackTime(page)).toBeGreaterThan(2.6);
  expect(await playbackTime(page)).toBeLessThan(2.8);
  const inspector = page.getByLabel("Inspector");
  await expect(inspector.getByText("Knee · left")).toBeVisible();
  await expect(inspector.getByRole("img", { name: /degrees of flexion/ })).toHaveAttribute(
    "aria-label",
    /^1(1[5-9]|2[0-2])\.\d degrees of flexion/,
  );

  // At the bottom of the squat, seen obliquely at a laptop size, the stage's text never piles
  // up: the joint notes, the force labels, the ring graduations and the HUD are all disjoint.
  if (renderer === "webgl2") {
    const viewport = page.viewportSize();
    await page.setViewportSize({ width: 1366, height: 768 });
    await expect
      .poll(() =>
        page.evaluate(() => {
          const stage = document.querySelector('section[aria-label="Stage"]');
          if (stage === null) return ["no stage"];
          const boxes = [
            ...stage.querySelectorAll<HTMLElement>("[data-marginalia], [data-force], [data-degree], [data-testid='stage-hud']"),
          ]
            .filter((element) => !element.hidden && element.getBoundingClientRect().width > 0)
            .map((element) => ({
              name: element.dataset.marginalia ?? element.dataset.force ?? element.dataset.degree ?? "hud",
              box: element.getBoundingClientRect(),
            }));
          const clashes: string[] = [];
          for (let i = 0; i < boxes.length; i += 1) {
            for (let j = i + 1; j < boxes.length; j += 1) {
              const a = boxes[i]!.box;
              const b = boxes[j]!.box;
              if (a.left < b.right - 1 && a.right > b.left + 1 && a.top < b.bottom - 1 && a.bottom > b.top + 1) {
                clashes.push(`${boxes[i]!.name} × ${boxes[j]!.name}`);
              }
            }
          }
          return clashes;
        }),
      )
      .toEqual([]);
    if (viewport !== null) await page.setViewportSize(viewport);
  }

  // Play advances the one clock; pause holds it.
  await page.getByRole("button", { name: "Play", exact: true }).click();
  const before = await playbackTime(page);
  await expect.poll(() => playbackTime(page), { timeout: 20_000 }).not.toBe(before);
  await page.getByRole("button", { name: "Pause", exact: true }).click();
  const held = await playbackTime(page);
  await page.waitForTimeout(400);
  expect(await playbackTime(page)).toBe(held);

  // One selection: the model tree selects the joint the inspector and stage show.
  await page.getByRole("button", { name: "Recordings & model" }).click();
  await page.getByRole("button", { name: /Thigh L/ }).click();
  await page.keyboard.press("Escape");
  await expect(inspector.getByText("Hip · left")).toBeVisible();
  await expect(page.getByLabel("Status")).toContainText("selection: hip_flexion_l");

  const endFrame = Number(await page.getByTestId("playback-frame").textContent()) - 1;
  expect(endFrame).toBeGreaterThan(0);
  // The folios.
  const folios = page.getByRole("navigation", { name: "Folios" });
  await folios.getByRole("button", { name: /Model Atlas/ }).click();
  await expect(page.getByRole("heading", { name: "The athlete and the bar, in the standing keyframe" })).toBeVisible();
  await expect(page.getByText(/Total 95\.0000 kg/)).toBeVisible();
  await folios.getByRole("button", { name: /Analysis/ }).click();
  await expect(page.getByRole("heading", { name: "Ledger of work and energy" })).toBeVisible();
  const review = page.getByRole("region", { name: "Signal review" });
  await expect(review.getByText(/Integral/).first()).toBeVisible();
  await review.getByLabel("Comparison recording").selectOption({ index: 1 });
  await expect(review.getByText(/RMS difference/)).toBeVisible();
  await review.getByRole("button", { name: "Set end at cursor" }).click();
  const reportDownload = page.waitForEvent("download");
  await review.getByRole("button", { name: /Diagnostic report/ }).click();
  const report = await reportDownload;
  expect(report.suggestedFilename()).toBe("diagnostic-report.json");
  expect(await report.failure()).toBeNull();
  const data = JSON.parse(await readFile(await report.path(), "utf8"));
  expect(data).toMatchObject({
    schema: "diagnostic-review-v1",
    trajectory_sha256: expect.stringMatching(new RegExp("^" + NOMINAL_TRAJECTORY)),
    manifest_sha256: expect.stringMatching(/^[a-f0-9]{64}$/),
    signal: "knee_flexion_l.angle_deg",
    unit: "deg",
    comparison: {
      id: await review.getByLabel("Comparison recording").inputValue(),
      trajectory_sha256: expect.stringMatching(/^[a-f0-9]{64}$/),
    },
  });
  const csvDownload = page.waitForEvent("download");
  await review.getByRole("button", { name: "Export CSV" }).click();
  const csv = await csvDownload;
  const lines = (await readFile(await csv.path(), "utf8")).trim().split(/\r?\n/);
  expect(lines.shift()).toBe("time_s,knee_flexion_l.angle_deg,comparison,primary_minus_comparison");
  expect(lines).toHaveLength(endFrame + 1);
  let sum = 0;
  let residualSum = 0;
  for (const [i, line] of lines.entries()) {
    const fields = line.split(",");
    expect(fields).toHaveLength(4);
    expect(fields).not.toContain("");
    const [time, a, b, delta] = fields.map(Number) as [number, number, number, number];
    expect(time).toBeCloseTo(i / 100, 7);
    expect(delta).toBeCloseTo(a - b, 10);
    sum += a;
    residualSum += delta;
  }
  const interval = { start: 0, end: endFrame, count: lines.length, start_s: 0 };
  expect(data.statistics.end_s).toBeCloseTo(endFrame / 100, 7);
  expect(data.comparison.statistics.end_s).toBeCloseTo(endFrame / 100, 7);
  expect(data.statistics).toMatchObject(interval);
  expect(data.comparison.statistics).toMatchObject(interval);
  expect(data.statistics.mean).toBeCloseTo(sum / lines.length, 9);
  expect(data.comparison.statistics.mean).toBeCloseTo(residualSum / lines.length, 9);
  await csv.delete();
  await report.delete();

  // A nonzero start catches exporters that always write the prefix of the recording.
  // Select it on the same linked plot, then cross-check the exact subset of the first export.
  const signal = review.getByRole("img", { name: /Left knee flexion/ });
  const rect = (await signal.boundingBox())!;
  await signal.click({ position: { x: 40 + (rect.width - 52) / 5.5, y: rect.height / 2 } });
  await review.getByRole("button", { name: "Set start at cursor" }).click();
  const windowEvent = page.waitForEvent("download");
  await review.getByRole("button", { name: /Diagnostic report/ }).click();
  const windowReport = await windowEvent;
  const slice = JSON.parse(await readFile(await windowReport.path(), "utf8"));
  const start = slice.statistics.start;
  expect(start).toBeGreaterThan(0);
  expect(start).toBeLessThan(endFrame);
  expect(slice).toMatchObject({
    dataset: data.dataset,
    manifest_sha256: data.manifest_sha256,
    recording: data.recording,
    trajectory_sha256: data.trajectory_sha256,
    comparison: { id: data.comparison.id, trajectory_sha256: data.comparison.trajectory_sha256 },
  });
  for (const stats of [slice.statistics, slice.comparison.statistics]) {
    expect(stats).toMatchObject({ start, end: endFrame, count: endFrame - start + 1 });
    expect(stats.start_s).toBeCloseTo(start / 100, 7);
    expect(stats.end_s).toBeCloseTo(endFrame / 100, 7);
  }
  const windowCsvEvent = page.waitForEvent("download");
  await review.getByRole("button", { name: "Export CSV" }).click();
  const windowCsv = await windowCsvEvent;
  const rows = (await readFile(await windowCsv.path(), "utf8")).trim().split(/\r?\n/).slice(1);
  expect(rows).toEqual(lines.slice(start));
  for (const [column, stats] of [[1, slice.statistics], [3, slice.comparison.statistics]] as const) {
    const values = rows.map(row => Number(row.split(",")[column]));
    const average = values.reduce((sum, value) => sum + value, 0) / values.length;
    const meanSquare = values.reduce((sum, value) => sum + value ** 2, 0) / values.length;
    expect(stats.mean).toBeCloseTo(average, 9);
    expect(stats.rms).toBeCloseTo(Math.sqrt(meanSquare), 9);
  }
  await windowCsv.delete();
  await windowReport.delete();
  await expect(page.getByText(/— balances/)).toBeVisible();
  await folios.getByRole("button", { name: /Evidence/ }).click();
  await expect(page.getByTestId("check-tally")).toContainText("22 pass · 0 fail");
  await expect(
    page.getByText(/The MuJoCo worker that generated them is not run by this read-only integration\./),
  ).toBeVisible();

  // An ablation: the register shows exactly what the checks reject.
  await page.getByRole("combobox", { name: "Stage recording" }).selectOption("dataset:ablation-no-internal-model");
  await expect(provenance).toContainText(ABLATION_TRAJECTORY, { timeout: 30_000 });
  await expect(page.getByTestId("check-tally")).toContainText("13 pass · 6 fail · 3 not evaluated");
  await expect(page.locator('tr[data-criterion="heel"]')).toHaveAttribute("data-status", "fail");
  await expect(page.locator('tr[data-criterion="momentum"]')).toHaveAttribute("data-status", "pass");

  // The ground changes everywhere, and the laboratory keeps working.
  await page.getByRole("button", { name: "Toggle color theme" }).click();
  await expect(page.locator(".wb-shell")).toHaveAttribute("data-theme", "light");
  await folios.getByRole("button", { name: /Laboratory/ }).click();
  await expect(page.locator(`[data-webgl="${renderer}"]`)).toBeVisible();

  // The window is the instrument: nothing overflows horizontally at the supported sizes.
  // Every pinned plot draws inside its own cell, never over its neighbour.
  for (const size of [
    { width: 1366, height: 768 },
    { width: 1920, height: 1200 },
  ]) {
    await page.setViewportSize(size);
    expect(await page.evaluate(() => document.documentElement.scrollWidth <= window.innerWidth)).toBe(true);
    await expect
      .poll(() =>
        page.evaluate(() =>
          [...document.querySelectorAll(".lab-dock-plots figure.lab-plot")].every((figure) => {
            const box = figure.getBoundingClientRect();
            const drawing = figure.querySelector(".lab-plot-frame > svg")?.getBoundingClientRect();
            return drawing !== undefined && drawing.left >= box.left - 0.5 && drawing.right <= box.right + 0.5;
          }),
        ),
      )
      .toBe(true);
  }

  // The shell itself never scrolls: each folio scrolls inside its own box, and nothing placed
  // absolutely in a folio (the plots' hidden value tables) extends the document past the window.
  for (const name of ["Analysis", "Evidence", "Model Atlas", "Study & Runs", "Laboratory"]) {
    await folios.getByRole("button", { name: new RegExp(name) }).click();
    await expect
      .poll(() =>
        page.evaluate(() => {
          window.scrollTo(0, 10_000);
          const moved = window.scrollY;
          window.scrollTo(0, 0);
          return { height: document.documentElement.scrollHeight <= window.innerHeight, moved };
        }),
      )
      .toEqual({ height: true, moved: 0 });
  }

  expect(await page.content()).not.toContain(harness.sidecar.credential);
  expect(failures).toEqual([]);
  expect(network.offenses).toEqual([]);
});

// Opt-in screenshots of every folio in both grounds, captured from the running application.
// Pixels only: no trace or DOM dump, and the page is checked to hold no credential or root.
// Decide before Playwright acquires the desktop session and workspace fixtures.
const screenshotTest = process.env.DYNAMISBENCH_UX_SCREENSHOTS === undefined ? test.skip : test;
screenshotTest("laboratory screenshots", async ({ page, harness }) => {
  test.setTimeout(300_000);
  const directory = process.env.DYNAMISBENCH_UX_SCREENSHOTS;

  if (directory === undefined) return;
  await mkdir(directory, { recursive: true });
  await page.setViewportSize({ width: 1920, height: 1200 });
  await page.waitForTimeout(500);
  await page.screenshot({ path: path.join(directory, "00-overview-studiolo.png") });
  await openLaboratory(page);
  expect(await page.content()).not.toContain(harness.sidecar.credential);

  const folios = page.getByRole("navigation", { name: "Folios" });
  const shoot = async (name: string) => {
    await page.waitForTimeout(700);
    await page.screenshot({ path: path.join(directory, `${name}.png`) });
  };
  // Seek with one pointer press on the track (a software renderer draws each step slowly).
  const seek = async (seconds: number) => {
    const track = page.getByRole("slider", { name: "Playback position" });
    const box = await track.boundingBox();
    if (box === null) throw new Error("the track has no box");
    const duration = Number(await track.getAttribute("aria-valuemax"));
    await track.click({ position: { x: (seconds / duration) * box.width, y: box.height - 6 } });
    await page.locator("body").click({ position: { x: 5, y: 5 } });
  };

  for (const ground of ["studiolo", "vellum"] as const) {
    if (ground === "vellum") {
      await page.getByRole("button", { name: "Toggle color theme" }).click();
      await expect(page.locator(".wb-shell")).toHaveAttribute("data-theme", "light");
    }
    await folios.getByRole("button", { name: /Laboratory/ }).click();
    await seek(2.2);
    await shoot(`10-laboratory-${ground}`);
    await folios.getByRole("button", { name: /Model Atlas/ }).click();
    await shoot(`20-atlas-${ground}`);
    await folios.getByRole("button", { name: /Analysis/ }).click();
    await shoot(`30-analysis-${ground}`);
    await folios.getByRole("button", { name: /Evidence/ }).click();
    await shoot(`40-evidence-${ground}`);
  }

  await page.getByRole("button", { name: "Toggle color theme" }).click();
  await page.getByRole("combobox", { name: "Stage recording" }).selectOption("dataset:ablation-no-internal-model");
  await expect(page.getByLabel("Provenance", { exact: true })).toContainText(ABLATION_TRAJECTORY, { timeout: 30_000 });
  await shoot("50-evidence-ablation-studiolo");
  await folios.getByRole("button", { name: /Laboratory/ }).click();
  await seek(3.5);
  await shoot("51-laboratory-ablation-studiolo");

  await page.getByRole("combobox", { name: "Stage recording" }).selectOption("dataset:repetition");
  await expect(page.getByLabel("Provenance", { exact: true })).toContainText(NOMINAL_TRAJECTORY, { timeout: 30_000 });
  const views = page.getByRole("button", { name: /View ·/ });
  await views.click();
  await page.getByRole("button", { name: "Sagittal" }).click();
  await page.keyboard.press("Escape");
  await page.getByRole("button", { name: "Balance" }).click();
  await page.getByRole("button", { name: "Contact" }).click();
  await seek(2.7);
  await shoot("60-laboratory-sagittal-bottom-studiolo");

  await views.click();
  await page.getByRole("group", { name: "Figure" }).getByRole("button", { name: "Scientific" }).click();
  await page.keyboard.press("Escape");
  await shoot("61-laboratory-sagittal-bottom-scientific-studiolo");
  await views.click();
  await page.getByRole("group", { name: "Figure" }).getByRole("button", { name: "Anatomical" }).click();

  await page.setViewportSize({ width: 1366, height: 768 });
  await page.getByRole("button", { name: "Oblique" }).click();
  await page.keyboard.press("Escape");
  await shoot("70-laboratory-1366x768-studiolo");
});
