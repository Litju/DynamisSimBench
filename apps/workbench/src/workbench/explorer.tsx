/**
 * The Explorer pane: the workspace's authority, grouped and selectable.
 *
 * It renders exactly what discovery published. An artifact's validity, diagnostics and
 * truncation flag are the API's facts; the pane adds hierarchy and a selection control, and
 * nothing that could be read as a scientific assessment of its own. Every selection is a
 * native button with listbox semantics: arrow keys move focus, Enter or Space selects,
 * and one option participates in the tab order.
 */

import { useRef, useState } from "react";
import { AlertTriangle, FileJson, FileText } from "lucide-react";

import type { ArtifactSummary, WorkspaceDiscoveryResponse } from "../api/types";
import { ArtifactFilters } from "./artifact-filters";
import { Badge } from "../ui/badge";
import { artifactCounts, groupArtifacts } from "./grouping";

export function ExplorerPane({
  discovery,
  selectedId,
  inspectionState,
  onSelect,
}: {
  discovery: WorkspaceDiscoveryResponse;
  selectedId: string | null;
  inspectionState: "pending" | "failed" | "available";
  onSelect(artifactId: string): void;
}) {
  const listRef = useRef<HTMLDivElement>(null);
  const [filter, setFilter] = useState("");
  const [invalidOnly, setInvalidOnly] = useState(false);
  const artifacts = discovery.artifacts.artifacts;
  const term = filter.trim().toLowerCase();
  const visible = artifacts.filter((artifact) =>
    (!invalidOnly || artifact.validation_status === "invalid") &&
    (!term || artifact.logical_reference.toLowerCase().includes(term) ||
      artifact.identifier?.toLowerCase().includes(term)),
  );
  const groups = groupArtifacts(visible);
  const counts = artifactCounts(artifacts);
  // Focus can move without committing a new inspection. Tab must leave
  // the list in either direction, even when selection is elsewhere.
  const [focusedId, setFocusedId] = useState<string | null>(null);
  const preferred = focusedId ?? selectedId;
  const tabStop = visible.some((item) => item.artifact_id === preferred)
    ? preferred
    : groups[0]?.artifacts[0]?.artifact_id;

  return (
    <section
      aria-labelledby="explorer-heading"
      className="flex min-h-0 flex-col gap-3"
    >
      <div className="flex items-baseline justify-between gap-2">
        <h2
          id="explorer-heading"
          className="text-sm font-semibold text-slate-800"
        >
          Explorer
        </h2>
        <span className="text-xs text-slate-500">
          {counts.total} artifact{counts.total === 1 ? "" : "s"}
        </span>
      </div>

      <div className="flex flex-wrap gap-1.5" aria-label="Artifact counts">
        <span className="w-full text-xs text-slate-500">
          Last successful source reads
        </span>
        <Badge tone={inspectionState === "available" ? "ready" : "neutral"}>
          {counts.valid} valid
        </Badge>
        <Badge tone={counts.invalid > 0 ? "danger" : "neutral"}>
          {counts.invalid} invalid
        </Badge>
      </div>

      {selectedId !== null && inspectionState !== "available" && (
        <p role="status" className="text-xs text-slate-500">
          {inspectionState === "pending"
            ? "Revalidating selected source."
            : "Current inspection unavailable."}{" "}
          Counts retain the last successful reads; they do not confirm current
          validation.
        </p>
      )}

      {discovery.issues.length > 0 && (
        <div className="rounded-md border border-amber-200 bg-amber-50 p-2 text-xs text-amber-800">
          <p className="font-medium">
            {discovery.issues.length} structural issue
            {discovery.issues.length === 1 ? "" : "s"} in the workspace layout
            {discovery.issues_truncated ? " (list truncated)" : ""}
          </p>
          <ul className="mt-1 space-y-1">
            {discovery.issues.map((issue, index) => (
              <li
                key={`${issue.code}-${issue.reference ?? "workspace"}-${index}`}
              >
                <span className="font-medium">{issue.code}</span>
                {issue.reference !== null && <span>: {issue.reference}</span>}
              </li>
            ))}
          </ul>
        </div>
      )}

      {counts.total > 0 && (
        <ArtifactFilters
          filter={filter}
          setFilter={setFilter}
          invalidOnly={invalidOnly}
          setInvalidOnly={setInvalidOnly}
          shown={visible.length}
          total={counts.total}
          selectionHidden={selectedId !== null && !visible.some(item => item.artifact_id === selectedId)}
        />
      )}

      {groups.length === 0 && counts.total > 0 ? (
        <p className="text-sm text-ink-2">No matching artifacts.</p>
      ) : groups.length === 0 ? (
        <p className="rounded-md border border-dashed border-slate-300 p-3 text-sm text-slate-500">
          This workspace holds no source-authority artifacts in the declared
          categories.
        </p>
      ) : (
        <div
          ref={listRef}
          className="min-h-0 overflow-y-auto pr-1"
          role="listbox"
          onBlur={(event) => {
            if (!event.currentTarget.contains(event.relatedTarget)) setFocusedId(null);
          }}
          aria-label="Workspace artifacts"
          onKeyDown={(event) => {
            const options = [
              ...(listRef.current?.querySelectorAll<HTMLButtonElement>(
                '[role="option"]',
              ) ?? []),
            ];
            const index = options.indexOf(event.target as HTMLButtonElement);
            if (index < 0) return;
            const next =
              event.key === "ArrowDown"
                ? (index + 1) % options.length
                : event.key === "ArrowUp"
                  ? (index - 1 + options.length) % options.length
                  : event.key === "Home"
                    ? 0
                    : event.key === "End"
                      ? options.length - 1
                      : -1;
            if (next >= 0) {
              event.preventDefault();
              options[next]?.focus();
            }
          }}
        >
          {groups.map((group) => (
            <div
              key={`${group.category}/${group.kind}`}
              className="mb-3"
              role="group"
              aria-label={`${group.category} / ${group.kind}`}
            >
              <div aria-hidden="true" className="px-1 text-xs font-semibold uppercase tracking-wide text-slate-500">
                {group.category} / {group.kind}
              </div>
              <ul className="mt-1 space-y-0.5" role="presentation">
                {group.artifacts.map((artifact) => (
                  <li key={artifact.artifact_id} role="presentation">
                    <ArtifactOption
                      artifact={artifact}
                      inspectionState={
                        artifact.artifact_id === selectedId
                          ? inspectionState
                          : "available"
                      }
                      onFocus={() => setFocusedId(artifact.artifact_id)}
                      tabIndex={artifact.artifact_id === tabStop ? 0 : -1}
                      selected={artifact.artifact_id === selectedId}
                      onSelect={onSelect}
                    />
                  </li>
                ))}
              </ul>
            </div>
          ))}
        </div>
      )}
    </section>
  );
}

function ArtifactOption({
  artifact,
  inspectionState,
  tabIndex,
  onFocus,
  selected,
  onSelect,
}: {
  artifact: ArtifactSummary;
  inspectionState: "pending" | "failed" | "available";
  tabIndex: number;
  onFocus(): void;
  selected: boolean;
  onSelect(artifactId: string): void;
}) {
  const Icon = artifact.authoring_format === "json" ? FileJson : FileText;
  const label = artifact.identifier ?? artifact.logical_reference;

  return (
    <button
      type="button"
      role="option"
      tabIndex={tabIndex}
      onFocus={onFocus}
      aria-selected={selected}
      onClick={() => onSelect(artifact.artifact_id)}
      className={
        "flex w-full items-start gap-2 rounded-md px-2 py-1.5 text-left text-sm transition-colors " +
        "focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-slate-400 " +
        (selected
          ? "bg-slate-200 text-slate-900"
          : "text-slate-700 hover:bg-slate-100")
      }
    >
      <Icon aria-hidden className="mt-0.5 h-4 w-4 shrink-0 text-slate-400" />
      <span className="min-w-0 flex-1">
        <span className="block truncate font-medium">{label}</span>
        <span className="block truncate text-xs text-slate-500">
          {artifact.logical_reference}
        </span>
      </span>
      {inspectionState !== "available" ? (
        <span className="mt-0.5 text-xs text-slate-500">
          {inspectionState === "pending" ? "Revalidating" : "Unavailable"}
        </span>
      ) : artifact.validation_status === "invalid" ? (
        <>
          <span className="sr-only">Invalid definition schema</span>
          <AlertTriangle aria-hidden className="mt-0.5 h-4 w-4 shrink-0 text-rose-600" />
        </>
      ) : (
        <span className="mt-0.5 text-xs text-emerald-700"><span className="sr-only">Schema </span><span>valid</span></span>
      )}
    </button>
  );
}
