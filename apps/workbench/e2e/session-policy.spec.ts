import { readFile } from "node:fs/promises";
import { expect } from "@playwright/test";
import { browserOnlyTest, test } from "./support/fixtures";

test("the ready document refuses injected scripts and connections outside the session", async ({
  page, harness, network,
}) => {
  const pin = page.locator('meta[http-equiv="Content-Security-Policy"]');
  await expect(pin).toHaveCount(1);
  const content = await pin.getAttribute("content");
  expect(content).toContain(harness.sidecar.origin);
  expect(content).not.toContain("*");
  const otherPort = new URL(harness.sidecar.origin).port === "49151" ? 49152 : 49151;

  // Record browser enforcement, not a DNS failure or the harness network guard.
  const result = await page.evaluate(async (port) => {
    const blocked: string[] = [];
    document.addEventListener("securitypolicyviolation", (event) => {
      blocked.push(event.effectiveDirective + " " + event.blockedURI);
    });
    const inline = document.createElement("script");
    inline.textContent = "document.body.dataset.untrusted = 'ran'";
    document.head.append(inline);
    const external = document.createElement("script");
    external.src = "https://outside.invalid/probe.js";
    document.head.append(external);
    await Promise.allSettled([
      fetch("https://outside.invalid/probe"),
      fetch(`http://127.0.0.1:${port}/probe`),
    ]);
    const until = performance.now() + 3000;
    while (new Set(blocked).size < 4 && performance.now() < until) {
      await new Promise(resolve => setTimeout(resolve, 20));
    }
    return { blocked, executed: document.body.dataset.untrusted === "ran" };
  }, otherPort);
  expect(result.executed).toBe(false);
  expect(result.blocked).toEqual(expect.arrayContaining([
    expect.stringMatching(/^script-src-elem inline/),
    expect.stringMatching(/^script-src-elem https:\/\/outside\.invalid/),
    expect.stringMatching(/^connect-src https:\/\/outside\.invalid/),
    expect.stringContaining("connect-src http://127.0.0.1:" + otherPort),
  ]));
  expect(network.offenses).toEqual([]);
});

// Exercise the production policy independently of Vite and the session bridge.
// This tests browser enforcement of the configuration, not native header delivery.
browserOnlyTest("the bundled policy admits local code and refuses inline code and remote images", async ({ page }) => {
  const config = JSON.parse(await readFile("../desktop/src-tauri/tauri.conf.json", "utf8"));
  const policy: string = config.app.security.csp;
  expect(policy).toContain("script-src 'self';");
  expect(policy).not.toContain("unsafe-eval");
  expect(policy).not.toContain("localhost:5173");
  const attempts: string[] = [];
  await page.route("**/*", async route => {
    const url = route.request().url();
    if (url === "http://tauri.localhost/") {
      await route.fulfill({
        contentType: "text/html",
        headers: { "Content-Security-Policy": policy },
        body: '<script src="/local.js"></script><script>document.title = "inline"</script><img src="https://outside.invalid/pixel">',
      });
    } else if (url === "http://tauri.localhost/local.js") {
      await route.fulfill({
        contentType: "application/javascript",
        body: `document.title = "local";
          document.addEventListener("securitypolicyviolation", event => {
            document.documentElement.classList.add(event.effectiveDirective);
          });`,
      });
    } else {
      attempts.push(url);
      await route.abort();
    }
  });
  await page.goto("http://tauri.localhost/");
  await expect(page.locator("html")).toHaveClass(/script-src-elem/);
  await expect(page.locator("html")).toHaveClass(/img-src/);
  await expect(page).toHaveTitle("local");
  expect(attempts).toEqual([]);
});

test("a ready document cancels off-origin navigation before dispatch", async ({ page, harness, network }) => {
  expect(harness.sidecar.origin).toMatch(/^http:\/\/127\.0\.0\.1:/);
  const original = page.url();
  const canceled = await page.evaluate(() => {
    let prevented = false;
    const navigation = (window as Window & { navigation?: EventTarget }).navigation;
    if (!navigation) throw new Error("Chromium Navigation API missing");
    navigation.addEventListener("navigate", event => {
      prevented = event.defaultPrevented;
    }, { once: true });
    location.assign("https://outside.invalid/navigation");
    return prevented;
  });
  expect(canceled).toBe(true);
  await expect(page).toHaveURL(original);
  await page.getByRole("link", { name: "Laboratory", exact: true }).click();
  await expect(page.getByRole("heading", { name: "Biomechanics Laboratory" })).toBeVisible();
  expect(network.offenses).toEqual([]);
});
