import { Splitter } from "./splitter";
import { Box, ChevronLeft, ChevronRight } from "lucide-react";

import { useQuery } from "@tanstack/react-query";
import { Link } from "@tanstack/react-router";
import { useState, type ReactNode } from "react";

import { ApiClientError } from "../api/errors";
import { apiQueryKeys, runListOptions } from "../api/queries";
import type { RunListResponse } from "../api/run-types";
import type { ArtifactSummary } from "../api/types";
import { useApiClient } from "../session/provider";

import { useUiStore } from "../store/ui";
import { LIVE_WORKSPACE_RUN_API_AVAILABLE, LIVE_WORKSPACE_RUN_API_UNAVAILABLE_MESSAGE } from "../laboratory/m1-capabilities";

/** What the workspace's runs are, as the run service read them back from their seals. */
function useRunSummary(workspaceId: string): { execution: string; evidence: string; available: boolean } {
  const client = useApiClient();
  const runs = useQuery({
    ...(client === null || !LIVE_WORKSPACE_RUN_API_AVAILABLE
      ? {
          queryKey: apiQueryKeys.runs(workspaceId),
          queryFn: (): Promise<RunListResponse> => Promise.reject(new Error(LIVE_WORKSPACE_RUN_API_UNAVAILABLE_MESSAGE)),
        }
      : runListOptions(client, workspaceId)),
    enabled: client !== null && LIVE_WORKSPACE_RUN_API_AVAILABLE,
    retry: false,
  });
  if (!LIVE_WORKSPACE_RUN_API_AVAILABLE) {
    return {
      execution: "Live workspace runs unavailable in M1",
      evidence: "Packaged diagnostic recordings are available in the Laboratory",
      available: true,
    };
  }
  if (runs.isError) {
    const unavailable = runs.error instanceof ApiClientError && runs.error.status === 503;
    return {
      execution: unavailable ? "Unavailable in this session" : "Could not be read",
      evidence: "—",
      available: false,
    };
  }
  if (runs.data === undefined) {
    return { execution: "Reading…", evidence: "Reading…", available: true };
  }
  const list = runs.data.runs;
  const active = list.filter((run) => run.progress?.active === true).length;
  const verified = list.filter((run) => run.status === "verified").length;
  const failed = list.filter((run) => run.status === "failed").length;
  const rejected = list.filter((run) => run.status === "rejected" || run.status === "incomplete").length;
  return {
    execution: list.length === 0 ? "No runs yet" : `${list.length} run${list.length === 1 ? "" : "s"}${active > 0 ? ` · ${active} active` : ""}`,
    evidence:
      list.length === 0
        ? "No sealed evidence yet"
        : `${verified} verified · ${failed} failed${rejected > 0 ? ` · ${rejected} rejected` : ""}`,
    available: true,
  };
}

export function WorkbenchLayout({
  navigator,
  inspector,
  content,
  artifact,
  workspaceId,
  status,
}: {
  navigator: ReactNode;
  inspector: ReactNode;
  content: ReactNode;

  artifact: ArtifactSummary | null;
  workspaceId: string;
  status: string;
}) {
  const { sidebarCollapsed, toggleSidebar, mode } = useUiStore();

  const [inspectorCollapsed, setInspectorCollapsed] = useState(false);

  const [layout, setLayout] = useState("bottom");
  const [left, setLeft] = useState(19);
  const [right, setRight] = useState(23);
  const [split, setSplit] = useState(52);

  const runs = useRunSummary(workspaceId);

  const [dock, setDock] = useState("source");

  const title =
    mode === "study"
      ? "Study & Model"
      : mode === "analysis"
        ? "Analysis & VVUQ"
        : "Evidence & Provenance";

  return (
    <>
      <h1 className="sr-only">Workspace</h1>

      <dl className="wb-context" aria-label="Scientific context">
        <div>
          <dt>Workspace</dt>
          <dd title={workspaceId}>
            <code>{workspaceId}</code>
          </dd>
        </div>

        <div>
          <dt>Source / model definition</dt>
          <dd>
            {artifact?.identifier ??
              artifact?.logical_reference ??
              "No source selected"}
          </dd>
        </div>

        <div>
          <dt>Source validation</dt>
          <dd>{status}</dd>
        </div>

        <div>
          <dt>Execution</dt>
          <dd>{runs.execution}</dd>
        </div>

        <div>
          <dt>Sealed evidence / assessment</dt>
          <dd>{runs.evidence}</dd>
        </div>
      </dl>

      <div
        className="wb-columns wb-resizable"
        style={{
          gridTemplateColumns: `${sidebarCollapsed ? "30px" : left + "%"} 8px minmax(0,1fr) 8px ${inspectorCollapsed ? "30px" : right + "%"}`,
        }}
      >
        <aside className="wb-pane" aria-label="Navigator">
          <div className="wb-pane-title">
            <span className={sidebarCollapsed ? "sr-only" : ""}>Navigator</span>
            <button
              type="button"
              onClick={toggleSidebar}
              aria-expanded={!sidebarCollapsed}
              aria-label={
                sidebarCollapsed ? "Expand Navigator" : "Collapse Navigator"
              }
            >
              {sidebarCollapsed ? (
                <ChevronRight size={14} />
              ) : (
                <ChevronLeft size={14} />
              )}
            </button>
          </div>

          {sidebarCollapsed ? (
            <span className="wb-rail">Navigator</span>
          ) : (
            <div className="wb-pane-body">{navigator}</div>
          )}
        </aside>

        {sidebarCollapsed ? <span className="wb-gutter" /> : <Splitter name="Navigator width" value={left} initial={19} onResize={setLeft} />}
        <section
          className="wb-lab"
          aria-label={mode === "lab" ? "Simulation Laboratory" : title}
        >
          {mode === "lab" ? (
            <>
              <div className="wb-pane wb-toolbar">
                <strong>Simulation Laboratory</strong>
                <Link
                  to="/laboratory"
                  search={{ workspace: workspaceId }}
                  className="wb-link-button"
                  aria-disabled={!runs.available}
                >
                  Open in the laboratory
                </Link>
                <span className="wb-tag">{runs.execution}</span>

                <button type="button" className="ml-auto" onClick={() => {
                  setLeft(19);
                  setRight(23);
                  setSplit(52);
                  setLayout("bottom");
                  if (sidebarCollapsed) toggleSidebar();
                  setInspectorCollapsed(false);
                }}>Reset layout</button>
                <label>
                  Layout{" "}
                  <select
                    aria-label="Laboratory layout"
                    aria-describedby="laboratory-layout-availability"
                    value={layout}
                    onChange={(e) => setLayout(e.target.value)}
                  >
                    <option value="bottom">Bottom</option>
                    <option value="side">Side</option>
                  </select>
                  <span id="laboratory-layout-availability" className="sr-only">The 3D scene of this workspace's runs is drawn in its laboratory.</span>
                </label>
              </div>

              <div
                className="wb-lab-content wb-resizable"
                data-layout={layout}
                style={{
                  gridTemplateRows: layout === "bottom" ? `${split}% 8px minmax(0,1fr)` : undefined,
                  gridTemplateColumns:
                    layout === "side"
                      ? `${split}% 8px minmax(0,1fr)`
                      : "minmax(0,1fr)",
                }}
              >
                <div className="wb-pane wb-scene">
                  <div className="wb-pane-title">
                    <span>Model scene</span>
                    <span className="wb-tag">IN THE LABORATORY</span>
                  </div>
                  <div className="wb-unavailable">
                    <Box size={36} strokeWidth={1} />
                    <strong>Inspect a recording or run a study</strong>
                    <p>
                      Inspect workspace definitions in Source content. For synchronized 3D
                      playback and plots, open the{" "}
                      <Link
                        to="/laboratory"
                        search={{ workspace: workspaceId, folio: "laboratory" }}
                        className="text-accent underline"
                      >
                        biomechanics laboratory
                      </Link>
                      .
                    </p>
                    <div className="wb-study-actions">
                      <Link className="wb-primary" to="/laboratory" search={{ workspace: workspaceId, folio: "study" }}>Study &amp; Runs</Link>
                      <Link className="wb-link-button" to="/laboratory" search={{ workspace: workspaceId, folio: "record" }}>Run evidence</Link>
                    </div>
                  </div>
                  <div className="wb-toolbar">
                    <span>{runs.execution}</span>
                    <span className="ml-auto">{runs.evidence}</span>
                  </div>
                </div>

                <Splitter name="Scene size" initial={52} value={split} horizontal={layout === "bottom"} onResize={setSplit} />
                <div className="wb-pane wb-dock" hidden={layout === "scene"}>
                  <div className="wb-toolbar" aria-label="Laboratory dock">
                    {(
                      [
                        ["source", "Source content"],
                        ["signals", "Signals"],
                        ["log", "Execution log"],
                      ] as const
                    ).map(([id, label]) => (
                      <button
                        key={id}
                        type="button"
                        aria-pressed={dock === id}
                        onClick={() => setDock(id)}
                      >
                        {label}
                      </button>
                    ))}
                  </div>

                  <div className="wb-pane-body" hidden={dock !== "source"}>
                    {content}
                  </div>

                  {dock !== "source" && (
                    <InTheLaboratory
                      workspaceId={workspaceId}
                      folio={dock === "signals" ? "laboratory" : "study"}
                      title={dock === "signals" ? "Recorded signals" : "Execution history"}
                      detail={
                        dock === "signals"
                          ? "Replay the reference squat alongside linked signal plots. These recordings are independent of your selected source."
                          : "Follow execution progress, inspect a refusal or reopen a run in Study & Runs."
                      }
                    />
                  )}
                </div>
              </div>
            </>
          ) : (
            <div className="wb-pane flex flex-1 flex-col">
              <div className="wb-pane-title">{title}</div>

              {mode === "study" ? (
                <div className="wb-pane-body">{content}</div>
              ) : (
                <InTheLaboratory
                  workspaceId={workspaceId}
                  folio={mode === "analysis" ? "analysis" : "record"}
                  title={mode === "analysis" ? "Recording analysis" : "Recording provenance"}
                  detail={
                    mode === "analysis"
                      ? "Compare recordings and inspect the work–energy ledger. This is not empirical validation."
                      : "Inspect verified run evidence or the separate packaged diagnostic records."
                  }
                />
              )}
            </div>
          )}
        </section>

        {inspectorCollapsed ? <span className="wb-gutter" /> : <Splitter name="Inspector width" value={right} initial={23} reverse onResize={setRight} />}
        <aside className="wb-pane" aria-label="Source Inspector">
          <div className="wb-pane-title">
            <span className={inspectorCollapsed ? "sr-only" : ""}>
              Source properties
            </span>
            <button
              type="button"
              onClick={() => setInspectorCollapsed(!inspectorCollapsed)}
              aria-expanded={!inspectorCollapsed}
              aria-label={
                inspectorCollapsed ? "Expand Inspector" : "Collapse Inspector"
              }
            >
              {inspectorCollapsed ? (
                <ChevronLeft size={14} />
              ) : (
                <ChevronRight size={14} />
              )}
            </button>
          </div>
          {inspectorCollapsed ? (
            <span className="wb-rail">Inspector</span>
          ) : (
            <div className="wb-pane-body">{inspector}</div>
          )}
        </aside>
      </div>
    </>
  );
}

function InTheLaboratory({
  workspaceId,
  folio,
  title,
  detail,
}: {
  workspaceId: string;
  folio: "laboratory" | "study" | "analysis" | "record";
  title: string;
  detail: string;
}) {
  return (
    <div className="wb-unavailable" role="status">
      <span className="wb-tag">IN THE LABORATORY</span>
      <strong>{title}</strong>
      <p>{detail}</p>
      <Link to="/laboratory" search={{ workspace: workspaceId, folio }} className="text-accent underline">
        Open the laboratory of this workspace
      </Link>
    </div>
  );
}
