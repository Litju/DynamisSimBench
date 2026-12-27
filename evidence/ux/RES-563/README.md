# Explorer, Activity and Modules accessibility checks

Tested on Windows x64 with the non-elevated Tauri development host, WebView2
159.0.4402.78 and the supervised Python sidecar on 2026-12-27. The [native
workspace receipt](main-uia.json) is from protected main `a7fa520` after PR #51.
The same binary served both frontend revisions in the [targeted axe-core
4.13.0 results](native-axe.json). The baseline was `a7fa520` and the retest was
`3b25295`. The debug process alone enabled loopback WebView2 test attachment.
No test script or accessibility library is added to the application.

| Native task | Before | After |
| --- | --- | --- |
| Explorer listbox | A heading appeared among grouped options | Named groups expose their options. The visual category labels remain. |
| Keyboard scroll of Activity | No focus target in an overflowing list | The named list received focus. End scrolled the full 13 px of overflow in the test session. |
| Light Modules folio numbers | Three flagged at 3.7 to 1 | Shared Ember Ink replaces the shape color. The open menu passed all 58 evaluated contrast nodes in each theme when tested separately. |
| Select and re-read | UI Automation observed three focus transfers, disappearance of obsolete content and restoration of the original digest on main | Browser regression again confirmed source identity, diagnostic and selection agreement through mutation. |

## Reproduction and limits

Use the synthetic workspace from `python/tools/e2e_workspace.py`. For the
long-name case, duplicate its invalid scenario in the same folder with filename
`long-synthetic-scenario-` followed by 65 lowercase x characters and `.json`.
Inspect the valid scenario on the default desktop, then the long invalid one
at 760 × 900, then open Modules and Tab into its first link. Repeat in both
themes. Run axe on the rendered document for color contrast, required ARIA
children and parents, ARIA attribute validity, allowed attributes and roles,
input names, required attributes, button and link names, labels, focusable
scroll regions and nested interactive controls. The JSON records rule counts
and one selector per finding without storing the page or the test roots.

No violations remained in those checks. Whole-document contrast checks were
incomplete for elements behind the open menu and in the scrolled narrow view.
The isolated menu retest had no incomplete results. Scrolling the narrow
Inspector into view separately yielded 22 contrast passes in dark mode.
The UI Automation scenario used the harness from PR #42 with its clean-tree
guard limited to tracked files as documented under RES-547.

Production build, 569 Vitest cases, 12 secured-sidecar journeys and a separate
overflowing Activity keyboard regression passed locally. One optional screenshot
test was skipped. Independent code review passed the production changes.
NVDA speech, physical display changes and human comprehension remain untested.
This receipt cannot close those gates or supersede historical CI failures.
