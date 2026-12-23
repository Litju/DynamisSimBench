import { createServer as createHttpServer } from "node:http";
import { pathToFileURL } from "node:url";
import { resolve } from "node:path";
import { createRequire } from "node:module";

const { createServer } = await import(pathToFileURL(resolve("../../node_modules/vite/dist/node/index.js")));
const { chromium } = createRequire(resolve("package.json"))("@playwright/test");
let controls = 0, other = 0, controlIcons = 0, navigation = 0, controlPhase = true;
const listener = createHttpServer((req, res) => {
  if (controlPhase && req.url === "/control") controls++;
  else if (controlPhase && req.url === "/favicon.ico") controlIcons++;
  else if (req.url === "/navigation") navigation++;
  else other++;
  res.writeHead(200, { "Content-Type": "text/html", "Cache-Control": "no-store" });
  res.end("<title>Disposable navigation destination</title><link rel='icon' href='data:,'>");
});
await new Promise((ok, fail) => {
  listener.once("error", fail);
  listener.listen(0, "127.0.0.1", ok);
});
const destination = "http://127.0.0.1:" + listener.address().port;
// Verify top-level navigation reaches this particular listener in a separate,
// ordinary Chromium context without any bridge, application data or credentials.
const browser = await chromium.launch({ executablePath: process.env.DYNAMISBENCH_E2E_CHROMIUM || undefined });
try {
  const page = await browser.newPage();
  await page.goto(destination + "/control");
  if (await page.title() !== "Disposable navigation destination" || controls !== 1) {
    throw Error("Listener control failed");
  }
} finally {
  await browser.close();
}
controlPhase = false;
const modulePath = resolve("native-boundary-check.js").replaceAll("\\", "/");
const probe = `
import { invoke, isTauri } from "@tauri-apps/api/core";
const button = document.createElement("button");
button.textContent = "Check desktop boundary";
document.body.append(button);
button.addEventListener("click", async () => {
  button.disabled = true;
  if (!isTauri() || location.pathname !== "/" || window !== window.top) return;
  const cmd = "dynamisbench_test_nonexistent_command";
  const publish = text => {
    const marker = document.createElement("p");
    marker.textContent = text;
    document.body.append(marker);
  };
  try {
    await invoke(cmd);
    publish("Unexpected command success");
    return;
  } catch (error) {
    if (error !== "Command " + cmd + " not found" && error !== "Command " + cmd + " not allowed by ACL") {
      publish("Inconclusive command result");
      return;
    }
    publish("Unknown command rejected");
  }
  const original = location.href;
  location.assign("${destination}/navigation");
  publish("Navigation requested");
  setTimeout(() => {
    if (location.href === original && document.contains(button)) publish("Original document retained");
  }, 3000);
}, {once:true});
`;
const server = await createServer({
  plugins: [{
    name: "local-native-boundary-test",
    enforce: "pre",
    resolveId(id) { if (id === "/native-boundary-check.js") return modulePath; },
    load(id) { if (id === modulePath) return probe; },
    configureServer(server) {
      server.middlewares.use("/native-boundary-count", (_req, res) => {
        res.setHeader("Content-Type", "application/json");
        res.end(JSON.stringify({controls, controlIcons, navigation, other}));
      });
    },
    transformIndexHtml() {
      return [{tag:"script", attrs:{type:"module",src:"/native-boundary-check.js"},injectTo:"body"}];
    }
  }],
  server: {strictPort:true, open:false},
});
await server.listen();
