import { expect } from "@playwright/test";
import { writeFile, mkdir } from "node:fs/promises";
import path from "node:path";
import { test } from "./support/fixtures";

// Real secured sidecar + production UI; only the Tauri IPC bootstrap is substituted.
test("approved shell preserves selection, pane controls and latest source status", async ({
  page,
  harness,
  network,
}) => {
  const liveRunRequests: string[] = [];
  page.on("request", (request) => {
    const pathname = new URL(request.url()).pathname;
    if (/(?:^|\/)(?:studies|runs)(?:\/|$)/.test(pathname)) liveRunRequests.push(pathname);
  });
  await page.getByLabel("Source root").fill(harness.workspace.sourceRoot);
  await page.getByLabel("Evidence root").fill(harness.workspace.evidenceRoot);
  await page
    .getByRole("button", { name: "Open workspace", exact: true })
    .click();
  await page.waitForURL(/\/workspace\/[A-Za-z0-9_-]+$/);
  const source = page.getByRole("option", { name: /sc\.loaded-cmj/ });
  await source.click();
  await expect(page.getByTestId("artifact-content")).toContainText(
    "Loaded countermovement jump",
  );
  // Execution is not offered here: the laboratory provides diagnostic playback.
  await expect(page.getByRole("button", { name: "Execute", exact: true })).toHaveCount(0);
  await expect(
    page.getByRole("link", { name: "Open in the laboratory", exact: true }),
  ).toBeVisible();
  await expect(page.getByText("Inspect a recording or run a study")).toBeVisible();
  await expect(page.getByLabel("Scientific context", { exact: true })).toContainText(
    "No runs yet",
  );
  await page
    .getByRole("button", { name: "Analysis & VVUQ", exact: true })
    .click();
  await expect(page.getByText("Recording analysis")).toBeVisible();
  await expect(page.getByText("IN THE LABORATORY", { exact: true })).toBeVisible();
  await expect(source).toHaveAttribute("aria-selected", "true");
  const divider = page.getByRole("separator", { name: "Navigator width" });
  await divider.press("ArrowRight");
  await expect(divider).toHaveAttribute("aria-valuenow", "21");
  await page.keyboard.press("Control+k");
  const commands = page.getByRole("dialog", { name: "Command palette" });
  await commands.getByRole("combobox").fill("theme");
  await expect(commands.getByRole("option")).toHaveCount(1);
  await page.keyboard.press("Escape");
  await expect(commands).toHaveCount(0);
  await expect(page.getByRole("link", { name: "Open the laboratory of this workspace" })).toHaveAttribute("href", /folio=analysis/);
  await page
    .getByRole("button", { name: "Simulation Laboratory", exact: true })
    .click();
  await page
    .getByRole("button", { name: "Collapse Inspector", exact: true })
    .click();
  await expect(
    page.getByRole("heading", { name: "Inspector", exact: true }),
  ).toBeHidden();
  await page
    .getByRole("button", { name: "Expand Inspector", exact: true })
    .click();
  await page
    .getByRole("button", { name: "Collapse Navigator", exact: true })
    .click();
  await page
    .getByRole("button", { name: "Expand Navigator", exact: true })
    .click();
  const list = page.getByRole("listbox", { name: "Workspace artifacts" });
  const other = list.getByRole("option", { selected: false });
  await page.getByRole("checkbox", { name: "Invalid only" }).focus();
  await page.keyboard.press("Tab");
  await expect(source).toBeFocused();
  await page.keyboard.press("ArrowDown");
  await expect(other).toBeFocused();
  await expect(other).toHaveAttribute("tabindex", "0");
  await expect(source).toHaveAttribute("tabindex", "-1");
  await expect(source).toHaveAttribute("aria-selected", "true");
  await expect(page.getByText(/Selection hidden by filters/)).toHaveCount(0);
  await page.keyboard.press("Tab");
  await expect(list.locator(":focus")).toHaveCount(0);
  await page.keyboard.press("Shift+Tab");
  await expect(source).toBeFocused();
  await page.keyboard.press("ArrowUp");
  await page.keyboard.press("Space");
  await expect(source).toHaveAttribute("aria-selected", "false");
  await page.keyboard.press("ArrowDown");
  await page.keyboard.press("Enter");
  await expect(source).toHaveAttribute("aria-selected", "true");
  await page.keyboard.press("End");
  await expect(
    page
      .getByRole("listbox", { name: "Workspace artifacts" })
      .getByRole("option")
      .last(),
  ).toBeFocused();
  await page.keyboard.press("Home");
  await expect(
    page
      .getByRole("listbox", { name: "Workspace artifacts" })
      .getByRole("option")
      .first(),
  ).toBeFocused();
  await expect(page.getByRole("option", { name: "Scene only", exact: true })).toHaveCount(0);
  await page.getByLabel("Laboratory layout").selectOption("side");
  await expect(page.getByLabel("Laboratory layout")).toHaveValue("side");
  const scene = page.getByRole("separator", { name: "Scene size" });
  await expect(scene).toHaveAttribute("aria-valuenow", "52");
  await expect(scene).toHaveAttribute("aria-valuemax", "80");
  await scene.press("ArrowRight");
  await expect(scene).toHaveAttribute("aria-valuenow", "54");
  await scene.dblclick();
  await expect(scene).toHaveAttribute("aria-valuenow", "52");
  const handle = (await scene.boundingBox())!;
  await page.mouse.move(handle.x + handle.width / 2, handle.y + handle.height / 2);
  await page.mouse.down();
  await page.mouse.move(handle.x + 38, handle.y + handle.height / 2, { steps: 3 });
  await page.mouse.up();
  expect(Number(await scene.getAttribute("aria-valuenow"))).toBeGreaterThan(52);
  await page.getByLabel("Laboratory layout").selectOption("bottom");
  await scene.press("Home");
  await expect(scene).toHaveAttribute("aria-valuenow", "20");
  await scene.press("ArrowDown");
  await expect(scene).toHaveAttribute("aria-valuenow", "22");
  await page.getByRole("button", { name: "Reset layout" }).click();
  await expect(scene).toHaveAttribute("aria-valuenow", "52");
  await expect(divider).toHaveAttribute("aria-valuenow", "19");
  const invalidOnly = page.getByRole("checkbox", { name: "Invalid only" });
  await invalidOnly.check();
  await expect(page.getByText(/Selection hidden by filters/)).toBeVisible();
  await invalidOnly.uncheck();
  await expect(page.getByText(/Selection hidden by filters/)).toHaveCount(0);
  await expect(
    page.getByRole("button", { name: "Re-read", exact: true }),
  ).toBeVisible();
  await expect(page.getByTestId("artifact-content")).toBeVisible();
  await expect(
    page.getByRole("button", { name: "Collapse navigation" }),
  ).toHaveCount(0);
  for (const width of [1024, 1280, 1600]) {
    await page.setViewportSize({ width, height: 900 });
    for (const layout of ["bottom", "side"]) {
      await page.getByLabel("Laboratory layout").selectOption(layout);
      expect(
        await page.evaluate(
          () => document.documentElement.scrollWidth <= window.innerWidth,
        ),
      ).toBe(true);
    }
  }
  await page.getByLabel("Laboratory layout").selectOption("bottom");
  await page.setViewportSize({ width: 1280, height: 900 });
  // The E2E entry has a different Vite root; ensure it includes production utility styles.
  expect(
    await page
      .locator("main > div")
      .evaluate((element) => getComputedStyle(element).display),
  ).toBe("flex");
  expect(
    await page
      .getByRole("heading", { name: "Workspace", exact: true })
      .evaluate((element) => getComputedStyle(element).position),
  ).toBe("absolute");
  // Opt-in screenshots contain no roots or credential; capture pixels only, no trace or DOM dump.
  if (process.env.DYNAMISBENCH_UX_SCREENSHOTS) {
    const directory = process.env.DYNAMISBENCH_UX_SCREENSHOTS;
    await mkdir(directory, { recursive: true });
    expect(await page.content()).not.toContain(harness.sidecar.credential);
    expect(await page.content()).not.toContain(harness.workspace.sourceRoot);
    // Studiolo (dark) is the default ground; the toggle turns to Vellum (light).
    await page.screenshot({
      path: path.join(directory, "production-lab-dark.png"),
    });
    await page.getByRole("button", { name: "Toggle color theme" }).click();
    await expect(page.locator(".wb-shell")).toHaveAttribute(
      "data-theme",
      "light",
    );
    await page.screenshot({
      path: path.join(directory, "production-lab-light.png"),
    });
  }
  // Hold then fail a real inspection request; cached Explorer facts must be explicit.
  let release!: () => void;
  const gate = new Promise<void>((resolve) => { release = resolve; });
  await page.route("**/artifacts/*", async (route) => { await gate; await route.abort("failed"); });
  await page.getByRole("button", { name: "Re-read", exact: true }).click();
  await expect(source.getByText("Revalidating", { exact: true })).toBeVisible();
  await expect(source.getByText("valid", { exact: true })).toHaveCount(0);
  await expect(page.getByText("Last successful source reads", { exact: true })).toBeVisible();
  await expect(page.getByText(/Counts retain the last successful reads/)).toBeVisible();
  release();
  await expect(source.getByText("Unavailable", { exact: true })).toBeVisible();
  await expect(source.getByText("valid", { exact: true })).toHaveCount(0);
  await expect(page.getByTestId("artifact-content")).toHaveCount(0);
  await page.unroute("**/artifacts/*");
  await page.getByRole("button", { name: "Re-read", exact: true }).click();
  await expect(page.getByTestId("artifact-content")).toContainText("Loaded countermovement jump");
  await expect(source.getByText("valid", { exact: true })).toBeVisible();
  const inspector = page.getByRole("region", { name: "Inspector", exact: true });
  const digest = inspector.locator("code").filter({ hasText: /^[a-f0-9]{64}$/ });
  await expect(digest).toBeVisible();
  const previousDigest = await digest.innerText();
  await expect(inspector).toContainText("sc.loaded-cmj");
  await expect(page.getByText(/Scientific validation requires separate evidence/)).toBeVisible();
  // Actual file mutation: the next inspection must supersede the discovery snapshot everywhere.
  await writeFile(
    path.join(harness.workspace.sourceRoot, harness.workspace.validReference),
    "{}",
    "utf8",
  );
  await page.getByRole("button", { name: "Re-read", exact: true }).click();
  await expect(
    page.getByText("No validated content is published for this artifact."),
  ).toBeVisible();
  await expect(page.getByText("2 invalid", { exact: true })).toBeVisible();
  await expect(page.getByText("0 valid", { exact: true })).toBeVisible();
  await expect(page.getByTestId("artifact-content")).toHaveCount(0);
  await expect(page.locator(".wb-context")).toContainText("invalid");
  await expect(inspector).not.toContainText(previousDigest);
  await expect(inspector.getByText("none published", { exact: true })).toHaveCount(3);
  await expect(inspector.getByRole("listitem").first()).toBeVisible();
  await expect(list.getByRole("option", { selected: true })).toHaveAccessibleName(/Invalid definition schema/i);
  await expect(page.getByRole("navigation", { name: "Open sources" })).toContainText(harness.workspace.validReference);
  const events = page.getByRole("list", { name: "Recent application events" });
  await expect.poll(() => events.evaluate(el => el.scrollHeight - el.clientHeight)).toBeGreaterThan(0);
  await events.press("End");
  await expect(events).toBeFocused();
  await expect.poll(() => events.evaluate(el => el.scrollTop)).toBeGreaterThan(0);
  await events.press("Home");
  await expect.poll(() => events.evaluate(el => el.scrollTop)).toBe(0);
  await page.getByRole("link", { name: "Open in the laboratory", exact: true }).click();
  await page.waitForURL(/\/laboratory\?workspace=/);
  await page.getByRole("navigation", { name: "Folios" }).getByRole("button", { name: /Study & Runs/ }).click();
  await expect(
    page.getByRole("heading", { name: "This workspace has no valid study" }),
  ).toBeVisible();
  expect(liveRunRequests.some((pathname) => pathname.endsWith("/runs"))).toBe(true);
  expect(liveRunRequests.some((pathname) => pathname.endsWith("/studies"))).toBe(true);
  if (process.env.DYNAMISBENCH_UX_SCREENSHOTS) {
    const directory = process.env.DYNAMISBENCH_UX_SCREENSHOTS;
    expect(await page.content()).not.toContain(harness.sidecar.credential);
    await mkdir(directory, { recursive: true });
    await page.screenshot({ path: path.join(directory, "05-study-runs-invalid-workspace.png") });
  }
  expect(network.offenses).toEqual([]);
});
