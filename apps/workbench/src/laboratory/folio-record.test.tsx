/**
 * The Evidence folio's read-only RES-569 canonical slice: an accessible table alternative with
 * explicit unit, frame, sign, time and transform provenance beside the sealed evidence tables.
 */

import { render, screen, within } from "@testing-library/react";
import { describe, expect, it } from "vitest";

import { RUN_EVIDENCE } from "../test/run-fixtures";
import { decodeRunEvidenceResponse } from "../api/run-decode";
import { RunEvidenceView } from "./folio-record";

const TRACE = {
  quantity_id: "q.squat.knee-flexion-left",
  quantity_version: "1.0.0",
  label: "Left knee flexion",
  description: "Angle of the left knee hinge.",
  unit: "rad",
  frame_id: "joint-hinge",
  sign_convention: "the named anatomical direction on both sides: flexion",
  sampling_kind: "uniform",
  time_basis: "relative_to_start",
  transform: "identity@1.0.0",
  source: "joint.knee_flexion_l.angle",
  rows: 3,
  series_sha256: "c".repeat(64),
  catalogue_schema: "dynamisbench.canonical-catalogue/1",
  native_samples_sha256: "d".repeat(64),
  claim: "First RES-569 native-to-canonical research slice claim.",
  limitations: ["Only q.squat.knee-flexion-left is normalized in this slice."],
  samples: [
    { t: 0, value: 0.4 },
    { t: 0.01, value: 0.5 },
    { t: 0.02, value: 0.6 },
  ],
};

function evidenceWithTrace() {
  const fixture = {
    ...(structuredClone(RUN_EVIDENCE) as Record<string, unknown>),
    canonical_trace: structuredClone(TRACE),
  };
  return decodeRunEvidenceResponse(fixture)!;
}

describe("the Evidence folio canonical trace", () => {
  it("renders the canonical table, provenance labels and claim without hiding the sealed evidence", () => {
    const evidence = evidenceWithTrace();
    render(
      <RunEvidenceView evidence={evidence} verifiedAt={Date.UTC(2026, 11, 27, 8, 0, 0)} />,
    );

    const traceSection = screen
      .getByRole("heading", { name: "Canonical trace" })
      .closest("section")!;
    expect(traceSection).toHaveTextContent(/q\.squat\.knee-flexion-left @ 1\.0\.0/);
    expect(traceSection).toHaveTextContent(/identity@1\.0\.0 ← joint\.knee_flexion_l\.angle/);
    expect(traceSection).toHaveTextContent(/joint-hinge/);
    expect(traceSection).toHaveTextContent(/uniform · relative_to_start/);
    expect(traceSection).toHaveTextContent(/Only q\.squat\.knee-flexion-left is normalized in this slice/);
    expect(traceSection).toHaveTextContent(/First RES-569 native-to-canonical research slice claim/);

    const chart = screen.getByRole("img", { name: "Left knee flexion, rad." });
    expect(chart.querySelector("[data-series]")).toHaveAttribute("data-series", TRACE.quantity_id);
    expect(chart.querySelector(".lab-plot-playhead")).toBeNull();
    const table = screen.getByRole("table", { name: "Canonical trace" });
    expect(within(table).getByRole("columnheader", { name: "t (s)" })).toBeInTheDocument();
    expect(within(table).getByRole("columnheader", { name: "q.squat.knee-flexion-left (rad)" })).toBeInTheDocument();
    expect(within(table).getAllByRole("row")).toHaveLength(4);
    expect(within(table).getByText(/3 samples/)).toBeInTheDocument();

    expect(screen.getByRole("heading", { name: "Chain of provenance" })).toBeInTheDocument();
    expect(screen.getByRole("table", { name: "Independent verification" })).toBeInTheDocument();
    expect(screen.getByRole("table", { name: "Benchmark metrics" })).toBeInTheDocument();
  });
});
