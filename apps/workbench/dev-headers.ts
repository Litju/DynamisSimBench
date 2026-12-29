import { createHash } from "node:crypto";
import { readFileSync } from "node:fs";
import react from "@vitejs/plugin-react";

// Trust only the installed React refresh preamble. Do not hash arbitrary HTML.
const config = JSON.parse(readFileSync(new URL("../desktop/src-tauri/tauri.conf.json", import.meta.url), "utf8"));
const preamble = react.preambleCode.replace("__BASE__", "/");
const hash = createHash("sha256").update(preamble).digest("base64");
export const devHeaders = {
  "Content-Security-Policy": (config.app.security.devCsp as string)
    .replace("script-src 'self'", `script-src 'self' 'sha256-${hash}'`),
};
