/**
 * M1 is the source-preserving, read-only Laboratory integration.
 *
 * The VM's RunSpec/preflight/start/cancel interface remains in the source tree for the later
 * approved execution phase, but this production route must not call it until the repository
 * accepts the native-evidence and run-service contracts (RES-555/561/569).
 *
 * RES-569 accepts the first read-only canonical evidence slice: a sealed workspace run's
 * verified execution/derived bundles can be inspected in the Evidence folio. Execution
 * commands, study catalogues and the full 3D workspace-run replay remain unavailable.
 */
export const LIVE_WORKSPACE_RUN_API_AVAILABLE = false;

export const LIVE_WORKSPACE_RUN_EVIDENCE_AVAILABLE = true;

export const LIVE_WORKSPACE_RUN_API_UNAVAILABLE_MESSAGE =
  "Workspace study catalogues, preflight, execution, cancellation and full workspace-run replay are not enabled in this integration. Sealed runs already in the workspace can be inspected read-only in the Evidence folio as the RES-569 canonical evidence slice. The packaged diagnostic recordings remain available; they are not workspace runs or sealed evidence.";
