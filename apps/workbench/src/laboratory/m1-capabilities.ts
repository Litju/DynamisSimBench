/**
 * Study & Runs is enabled for the accepted local run service (RES-962).
 *
 * The catalogue, preflight, bounded execution, cancellation and verified-run replay are
 * served by the composition root's local run service. REFUSED or unavailable service answers
 * are rendered by the folio; the workbench itself never fabricates a result.
 *
 * RES-569's read-only canonical evidence slice remains available in the Evidence folio.
 */
export const LIVE_WORKSPACE_RUN_API_AVAILABLE = true;

export const LIVE_WORKSPACE_RUN_EVIDENCE_AVAILABLE = true;

export const LIVE_WORKSPACE_RUN_API_UNAVAILABLE_MESSAGE =
  "Workspace study catalogues and runs require the local run service, which is unavailable in this application session. The packaged diagnostic recordings remain available; they are not workspace runs or sealed evidence.";
