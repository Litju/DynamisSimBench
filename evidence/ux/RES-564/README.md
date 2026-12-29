# RES-564 · Native navigation checks

At revision `68d49c2`, a non-elevated Windows 10.0.26300 session using WebView2
159.0.4402.78 retained the workbench document after an off-origin navigation
attempt, yet the test listener received one request for the navigation URL.
At `b965eac` the same test received zero navigation requests. Both builds
rejected the synthetic unknown command, allowed the Laboratory route and
closed the Python sidecar. The Rust executable was unchanged. The fix was in
the frontend served by Vite.

## Reproduce from a clean Windows checkout

Use PowerShell 7, the locked pnpm and Python environments, and the Playwright
Chromium installation used by the frontend suite. Close the desktop and free
port 5173. From the repository root run the following commands.

```powershell
cargo build --locked --manifest-path apps/desktop/src-tauri/Cargo.toml
pwsh -NoProfile -File evidence/ux/RES-564/Test-NativeBoundary.ps1 -Checkout .
```

The script requires a non-elevated interactive desktop. It launches an
instrumented development server using the normal Vite config and adds a
test-only module. It then launches the real Tauri binary and invokes the
check through Windows UI Automation. A separate Chromium context first
navigates to the disposable listener to establish reachability. The test
counts control requests, control favicons, navigation requests and all other
traffic separately. It records no headers, request bodies or live URLs.

Require exit zero and a passing JSON receipt. The gate requires a specific
unknown-command rejection, an attempted navigation, the original document
after three seconds, no navigation or unclassified requests through host
shutdown, a successful Laboratory transition and Python process cleanup.
The script hashes the existing executable. Build it first to avoid testing
a stale binary. Write receipts outside the clean checkout.

This measures a cancellable same-window navigation to a second loopback
origin. It cannot establish that every form of departure is blocked. The
native origin guard remains necessary. Installed packages, new windows,
non-cancelable transitions and arbitrary trusted-script execution remain
outside this check.
