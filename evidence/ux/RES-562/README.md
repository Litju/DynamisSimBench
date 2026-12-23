# RES-562 Windows workspace observations

The desktop rejected a nonexistent source root and then opened the two
synthetic roots. Both source revisions showed a live event stream, one valid
and one invalid scenario. Selecting the valid scenario exposed the Python
fixture's semantic digest. Selecting the invalid scenario removed it.
After replacing the valid file with an empty JSON object and invoking Re-read,
the accessibility tree exposed two invalid scenarios and a schema diagnostic.
The prior title and digest disappeared. Restoring the exact bytes and invoking
Re-read restored the original digest and counts.

| Development build | Vite CSP header detected | Workspace sequence | UI Automation focus | Shutdown |
| --- | --- | --- | --- | --- |
| [1eefed6](baseline.json), main c7040b0 plus harness only | No | Pass | 3 of 3 | Exit 0, Python children exited |
| [f84c588](hardened.json), RES-564 branch | Yes | Pass | 3 of 3 | Exit 0, Python children exited |

The same PowerShell script ran on a non-elevated Windows account with WebView2
159.0.4402.78 at 96 DPI. The development header check examines two directives
on the Vite response. It does not establish enforcement or package behavior.
The second build is an independent source revision under review.

## Reproduce

Use a clean Windows checkout with locked Python and pnpm dependencies, PowerShell
7 and an interactive desktop. Close the application and free port 5173. Keep
the harness and its output outside the checkout when testing an older revision.
Build the current binary before each run. Its hash is recorded separately from
the Git revision. A clean source tree alone cannot guarantee a current binary.

```powershell
cargo build --locked --manifest-path apps/desktop/src-tauri/Cargo.toml -j 1
pwsh -NoProfile -File evidence/ux/RES-562/Test-NativeWorkspace.ps1 -Checkout .
```

The harness uses the native window handle and Windows UI Automation to invoke
the real controls. It creates a private temporary workspace using the repository
fixture tool, edits only its valid scenario and removes the fixture on exit.
Use the process exit code and workspace_pass for the data journey. Review
uia_focus separately. Focus is sampled for up to two seconds per selection.

## Limits and preliminary attempts

An initial harness expected each count in one text node. Discovery opened
but that assertion failed. The final check normalizes whitespace across
adjacent accessible names. An immediate focus read also returned false
before focus settled. The receipts above use the same revised checks.
Neither attempt established a general WebView2 attachment failure.

This is development evidence only. No screenshots or UI tree dumps were
saved because the form includes filesystem paths. Installed operation,
physical keyboard input, NVDA speech, visual contrast and overflow, other
display scales, user comprehension, crash/relaunch and scientific validation
are outside this check. Hosted Chromium tests remain separate.
