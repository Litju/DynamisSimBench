/**
 * Folio VII · Inverse Dynamics: verified review of a workspace measured-motion inverse-dynamics run.
 *
 * Everything drawn here comes from verified re-reads of the same sealed run: the
 * `inverse-dynamics` read model (model descriptor, synchronized inputs, canonical channels and
 * native geometry) and the evidence read model (both seals, numerical verification, benchmark
 * metrics and predeclared checks). The 3D preview, plots, joint inspector, interval statistics
 * and run comparison share one playback clock and one frozen sample table; the folio never runs
 * a solver or reconstructs a model.
 */

import { useQuery } from "@tanstack/react-query";
import { useEffect, useMemo, useState, type PointerEvent as ReactPointerEvent } from "react";

import { ApiClientError } from "../api/errors";
import { runEvidenceOptions, runInverseDynamicsOptions, runListOptions } from "../api/queries";
import type {
  AdapterCheckView,
  OpenSimInverseDynamicsRunResponse,
  RunEntry,
  RunEvidenceResponse,
  RunListResponse,
} from "../api/run-types";
import { useLabData } from "./data";
import {
  INVERSE_DYNAMICS_JOINTS,
  OPEN_SIM_INVERSE_DYNAMICS_REALIZATION_ID,
  alignedForComparison,
  channelOfInverseDynamics,
  intervalStats,
  jointStateAt,
  maxAbsDifference,
  seriesOfInverseDynamics,
  type InverseDynamicsJointKey,
} from "./inverse-dynamics";
import { Plot, type PlotSeries } from "./plot";
import { formatNumber, shortDigest } from "./series";
import { useLaboratoryStore } from "./store";

const PIGMENTS = ["var(--dy-gold, #b08938)", "var(--dy-lapis, #2f5d8a)", "var(--dy-sanguine, #a43d33)"];
const ZERO_SPANS = [] as const;

function describeError(error: unknown): string {
  if (error instanceof ApiClientError) {
    return error.apiMessage ?? error.message;
  }
  return "The request could not be completed.";
}

function pointAt(
  view: OpenSimInverseDynamicsRunResponse,
  prefix: string,
  frame: number,
): readonly [number, number, number] | null {
  const x = seriesOfInverseDynamics(view, `${prefix}.x`)?.[frame];
  const y = seriesOfInverseDynamics(view, `${prefix}.y`)?.[frame];
  const z = seriesOfInverseDynamics(view, `${prefix}.z`)?.[frame];
  if (x === undefined || y === undefined || z === undefined) {
    return null;
  }
  return [x, y, z];
}

interface Projected {
  readonly sx: number;
  readonly sy: number;
}

function project(
  point: readonly [number, number, number],
  yaw: number,
  pitch: number,
  zoom: number,
): Projected {
  const [px, py, pz] = point;
  const cosY = Math.cos(yaw);
  const sinY = Math.sin(yaw);
  const rx = px * cosY + pz * sinY;
  const rz = -px * sinY + pz * cosY;
  const cosP = Math.cos(pitch);
  const sinP = Math.sin(pitch);
  const ry = py * cosP - rz * sinP;
  const scale = 255 * zoom;
  return { sx: 250 + rx * scale, sy: 250 - (ry - 0.45) * scale };
}

function downloadFile(filename: string, content: string, mediaType: string): void {
  const blob = new Blob([content], { type: mediaType });
  const url = URL.createObjectURL(blob);
  const anchor = document.createElement("a");
  anchor.href = url;
  anchor.download = filename;
  anchor.click();
  URL.revokeObjectURL(url);
}

export function InverseDynamicsFolio() {
  const { client, workspaceId } = useLabData();
  const selectedRunId = useLaboratoryStore((state) => state.inverseDynamicsRunId);
  const openInverseDynamics = useLaboratoryStore((state) => state.openInverseDynamics);
  const inspectEvidence = useLaboratoryStore((state) => state.inspectEvidence);
  const setFolio = useLaboratoryStore((state) => state.setFolio);
  const setTimebase = useLaboratoryStore((state) => state.setTimebase);
  const seek = useLaboratoryStore((state) => state.seek);
  const pause = useLaboratoryStore((state) => state.pause);

  const runsQuery = useQuery({
    ...(workspaceId === null
      ? {
          queryKey: ["api", "workspace", "none", "runs"] as const,
          queryFn: (): Promise<RunListResponse> => Promise.reject(new Error("no workspace")),
          enabled: false,
        }
      : runListOptions(client, workspaceId)),
    enabled: workspaceId !== null,
  });
  const runs: readonly RunEntry[] = runsQuery.data?.runs ?? [];
  const inverseDynamicsRuns = useMemo(
    () => runs.filter((run) => run.realization_id === OPEN_SIM_INVERSE_DYNAMICS_REALIZATION_ID),
    [runs],
  );
  const verifiedRuns = useMemo(
    () => inverseDynamicsRuns.filter((run) => run.status === "verified"),
    [inverseDynamicsRuns],
  );
  const selectedId =
    selectedRunId !== null && inverseDynamicsRuns.some((run) => run.run_id === selectedRunId)
      ? selectedRunId
      : (verifiedRuns[0]?.run_id ?? inverseDynamicsRuns[0]?.run_id ?? null);
  const selectedRun = inverseDynamicsRuns.find((run) => run.run_id === selectedId) ?? null;
  const viewQuery = useQuery({
    ...(workspaceId !== null && selectedId !== null
      ? runInverseDynamicsOptions(client, workspaceId, selectedId)
      : {
          queryKey: ["api", "workspace", "none", "runs", "none", "inverse-dynamics"] as const,
          queryFn: (): Promise<OpenSimInverseDynamicsRunResponse> =>
            Promise.reject(new Error("no inverse-dynamics run")),
          enabled: false,
        }),
    enabled: workspaceId !== null && selectedId !== null && selectedRun?.status === "verified",
  });
  const evidenceQuery = useQuery({
    ...(workspaceId !== null && selectedId !== null
      ? runEvidenceOptions(client, workspaceId, selectedId)
      : {
          queryKey: ["api", "workspace", "none", "runs", "none", "evidence"] as const,
          queryFn: (): Promise<RunEvidenceResponse> => Promise.reject(new Error("no run")),
          enabled: false,
        }),
    enabled: workspaceId !== null && selectedId !== null,
  });

  const view = viewQuery.data;
  useEffect(() => {
    if (view !== undefined) {
      setTimebase({
        period: view.sample_period_s,
        count: view.rows,
        duration: view.duration_s,
      });
      seek(0);
      pause();
    }
  }, [view, setTimebase, seek, pause]);

  if (workspaceId === null) {
    return (
      <div className="lab-folio lab-opensim">
        <section className="lab-card">
          <h2 className="lab-card-title lab-display">No workspace is bound to the laboratory</h2>
          <p>Open a workspace with an OpenSim inverse-dynamics study to inspect its verified runs.</p>
        </section>
      </div>
    );
  }

  const openEvidence = (runId: string) => {
    inspectEvidence(runId);
    setFolio("record");
  };

  return (
    <div className="lab-folio lab-opensim lab-id">
      <section className="lab-card lab-opensim-header" aria-labelledby="inverse-dynamics-title">
        <h2 id="inverse-dynamics-title" className="lab-card-title lab-display">
          Inverse dynamics · measured-motion net joint moments
        </h2>
        <p className="lab-marginal">
          Verified reopen: both seals and provenance are re-checked on every read. Real OpenSim 4.6
          InverseDynamicsSolver execution with synchronized ground-reaction force, moment and CoP inputs; synthetic
          planar fixture; net generalized joint moments only, not muscles, joint contact loads or empirical validation.
        </p>
        <div className="lab-opensim-select">
          <label className="lab-field">
            <span>Verified inverse-dynamics run</span>
            <select
              aria-label="Verified inverse-dynamics run"
              value={selectedId ?? ""}
              onChange={(event) =>
                openInverseDynamics(event.target.value === "" ? null : event.target.value)
              }
            >
              {inverseDynamicsRuns.map((run) => (
                <option key={run.run_id} value={run.run_id}>
                  {run.run_id} · {run.case_id || "run"} · {run.status}
                </option>
              ))}
            </select>
          </label>
          {selectedRun !== null ? (
            <button
              type="button"
              className="lab-action"
              onClick={() => openEvidence(selectedRun.run_id)}
            >
              Evidence folio
            </button>
          ) : null}
        </div>
        {inverseDynamicsRuns.length === 0 ? (
          <p className="lab-note">
            No verified inverse-dynamics run of this workspace yet. Run the OpenSim inverse-dynamics study in Study
            &amp; Runs.
          </p>
        ) : null}
        {runsQuery.isError ? (
          <p className="lab-refusal" role="alert">
            The workspace runs could not be read: {describeError(runsQuery.error)}
          </p>
        ) : null}
        {selectedRun !== null && selectedRun.status !== "verified" ? (
          <p className="lab-note">
            The selected run is {selectedRun.status}; only verified runs are shown here.
          </p>
        ) : null}
      </section>

      {selectedId !== null && selectedRun?.status === "verified" && viewQuery.isError ? (
        <section className="lab-card" role="alert">
          <p className="lab-refusal">
            The inverse-dynamics run view could not be read: {describeError(viewQuery.error)}
          </p>
        </section>
      ) : null}
      {view !== undefined ? (
        <VerifiedInverseDynamicsView
          view={view}
          evidence={evidenceQuery.data}
          evidenceError={evidenceQuery.error}
          onEvidence={openEvidence}
          otherRuns={verifiedRuns.filter((run) => run.run_id !== view.run_id)}
        />
      ) : selectedId !== null && selectedRun?.status === "verified" ? (
        <section className="lab-card" aria-busy="true">
          <p className="lab-marginal">re-verifying seals and reading the inverse-dynamics run view…</p>
        </section>
      ) : null}
    </div>
  );
}

function VerifiedInverseDynamicsView({
  view,
  evidence,
  evidenceError,
  onEvidence,
  otherRuns,
}: {
  view: OpenSimInverseDynamicsRunResponse;
  evidence: RunEvidenceResponse | undefined;
  evidenceError: unknown;
  onEvidence: (runId: string) => void;
  otherRuns: readonly RunEntry[];
}) {
  const { client, workspaceId } = useLabData();
  const time = useLaboratoryStore((state) => state.time);
  const playing = useLaboratoryStore((state) => state.playing);
  const seek = useLaboratoryStore((state) => state.seek);
  const stepFrame = useLaboratoryStore((state) => state.stepFrame);
  const togglePlay = useLaboratoryStore((state) => state.togglePlay);
  const pause = useLaboratoryStore((state) => state.pause);
  const [yaw, setYaw] = useState(-0.6);
  const [pitch, setPitch] = useState(0.25);
  const [zoom, setZoom] = useState(1.0);
  const [selectedJointKey, setSelectedJointKey] = useState<InverseDynamicsJointKey>("hip_flexion");
  const [compareChoice, setCompareChoice] = useState("");
  const [intervalStart, setIntervalStart] = useState(0);
  const [intervalEnd, setIntervalEnd] = useState(view.duration_s);

  const frame = Math.min(
    view.rows - 1,
    Math.max(0, Math.round(Number.isFinite(time) ? time / view.sample_period_s : 0)),
  );
  const selectedJoint =
    INVERSE_DYNAMICS_JOINTS.find((joint) => joint.key === selectedJointKey) ??
    INVERSE_DYNAMICS_JOINTS[0];
  const t = useMemo(
    () => Float64Array.from({ length: view.rows }, (_, index) => index * view.sample_period_s),
    [view.rows, view.sample_period_s],
  );
  const tValues = useMemo(() => Array.from(t), [t]);
  const compareId = otherRuns.some((run) => run.run_id === compareChoice)
    ? compareChoice
    : (otherRuns[0]?.run_id ?? null);
  const compareQuery = useQuery({
    ...(workspaceId !== null && compareId !== null
      ? runInverseDynamicsOptions(client, workspaceId, compareId)
      : {
          queryKey: ["api", "workspace", "none", "runs", "none", "inverse-dynamics"] as const,
          queryFn: (): Promise<OpenSimInverseDynamicsRunResponse> =>
            Promise.reject(new Error("no comparison run")),
          enabled: false,
        }),
    enabled: workspaceId !== null && compareId !== null,
  });
  const compareView = compareQuery.data;

  const jointSeries = useMemo<PlotSeries[]>(
    () =>
      INVERSE_DYNAMICS_JOINTS.map((joint, index) => {
        const channel = channelOfInverseDynamics(view, joint.angleQuantityId);
        return {
          key: joint.angleQuantityId,
          label: channel?.label ?? joint.label,
          values: channel === undefined ? undefined : Float64Array.from(channel.values),
          color: PIGMENTS[index % PIGMENTS.length] ?? "var(--dy-ink)",
        };
      }),
    [view],
  );
  const momentSeries = useMemo<PlotSeries[]>(
    () =>
      INVERSE_DYNAMICS_JOINTS.map((joint, index) => {
        const channel = channelOfInverseDynamics(view, joint.momentQuantityId);
        return {
          key: joint.momentQuantityId,
          label: channel?.label ?? joint.label,
          values: channel === undefined ? undefined : Float64Array.from(channel.values),
          color: PIGMENTS[index % PIGMENTS.length] ?? "var(--dy-ink)",
        };
      }),
    [view],
  );
  const forceSeries = useMemo<PlotSeries[]>(
    () =>
      (["x", "y", "z"] as const).map((axis, index) => ({
        key: `external-force-${axis}`,
        label: `Ground force ${axis.toUpperCase()}`,
        values:
          seriesOfInverseDynamics(view, `external_force.${axis}`) === undefined
            ? undefined
            : Float64Array.from(seriesOfInverseDynamics(view, `external_force.${axis}`) ?? []),
        color: PIGMENTS[index % PIGMENTS.length] ?? "var(--dy-ink)",
      })),
    [view],
  );
  const kineticChannel = channelOfInverseDynamics(view, "q.opensim.id-total-kinetic-energy");
  const residualChannel = channelOfInverseDynamics(
    view,
    "q.opensim.id-moment-verification-residual-max",
  );
  const kineticSeries = useMemo<PlotSeries[]>(
    () => [
      {
        key: "kinetic",
        label: "Total kinetic energy",
        values:
          kineticChannel === undefined ? undefined : Float64Array.from(kineticChannel.values),
        color: PIGMENTS[0] ?? "var(--dy-ink)",
      },
    ],
    [kineticChannel],
  );
  const residualSeries = useMemo<PlotSeries[]>(
    () => [
      {
        key: "residual",
        label: "OpenSim–analytical moment residual max",
        values:
          residualChannel === undefined ? undefined : Float64Array.from(residualChannel.values),
        color: PIGMENTS[2] ?? "var(--dy-ink)",
      },
    ],
    [residualChannel],
  );

  const skeleton = useMemo(() => {
    const bodies = view.model.bodies.map((body) => ({
      name: body.name,
      point: pointAt(view, `body.${body.name}.origin`, frame),
    }));
    const markers = view.model.markers.map((marker) => ({
      name: marker.name,
      model: pointAt(view, `marker.${marker.name}.model`, frame),
    }));
    return { bodies, markers };
  }, [view, frame]);
  const toSvg = (point: readonly [number, number, number] | null) =>
    point === null ? null : project(point, yaw, pitch, zoom);
  const line = (a: Projected | null, b: Projected | null, className: string, key: string) =>
    a === null || b === null ? null : (
      <line key={key} className={className} x1={a.sx} y1={a.sy} x2={b.sx} y2={b.sy} />
    );
  const bodyPoint = (name: string) =>
    toSvg(skeleton.bodies.find((body) => body.name === name)?.point ?? null);
  const markerPoint = (name: string) =>
    toSvg(skeleton.markers.find((marker) => marker.name === name)?.model ?? null);
  const hip = bodyPoint("thigh");
  const knee = bodyPoint("shank");
  const ankle = bodyPoint("foot");
  const toe = markerPoint("toe");
  const heel = markerPoint("heel");

  const forceX = seriesOfInverseDynamics(view, "external_force.x")?.[frame] ?? 0;
  const forceY = seriesOfInverseDynamics(view, "external_force.y")?.[frame] ?? 0;
  const forceZ = seriesOfInverseDynamics(view, "external_force.z")?.[frame] ?? 0;
  const copX = seriesOfInverseDynamics(view, "external_cop.x")?.[frame] ?? 0;
  const copY = seriesOfInverseDynamics(view, "external_cop.y")?.[frame] ?? 0;
  const copZ = seriesOfInverseDynamics(view, "external_cop.z")?.[frame] ?? 0;
  const torqueZ = seriesOfInverseDynamics(view, "external_moment.z")?.[frame] ?? 0;
  const copPoint = toSvg([copX, copY, copZ]);
  const forceTip = toSvg([
    copX + forceX * 0.0006,
    copY + forceY * 0.0006,
    copZ + forceZ * 0.0006,
  ]);
  const jointStates = INVERSE_DYNAMICS_JOINTS.map((joint) => ({
    joint,
    state: jointStateAt(view, joint, frame),
  }));
  const selectedState = jointStateAt(view, selectedJoint, frame);
  const jointLabelPoint = (key: InverseDynamicsJointKey) => {
    if (key === "hip_flexion") return hip;
    if (key === "knee_flexion") return knee;
    return ankle;
  };
  const currentForceMagnitude = Math.sqrt(forceX * forceX + forceY * forceY + forceZ * forceZ);

  const drag = (event: ReactPointerEvent<SVGSVGElement>) => {
    if (!event.currentTarget.hasPointerCapture(event.pointerId)) {
      return;
    }
    const rect = event.currentTarget.getBoundingClientRect();
    const dx = (event.movementX / Math.max(1, rect.width)) * 3;
    const dy = (event.movementY / Math.max(1, rect.height)) * 2;
    setYaw((value) => value + dx);
    setPitch((value) => Math.max(-1.2, Math.min(1.2, value + dy)));
  };
  const seekFromBar = (event: ReactPointerEvent<HTMLDivElement>) => {
    const rect = event.currentTarget.getBoundingClientRect();
    const ratio = Math.min(1, Math.max(0, (event.clientX - rect.left) / Math.max(1, rect.width)));
    pause();
    seek(ratio * view.duration_s);
  };

  const intervalRows = useMemo(
    () =>
      INVERSE_DYNAMICS_JOINTS.map((joint) => {
        const channel = channelOfInverseDynamics(view, joint.momentQuantityId);
        return {
          joint,
          stats:
            channel === undefined
              ? null
              : intervalStats(tValues, channel.values, intervalStart, intervalEnd),
        };
      }),
    [view, tValues, intervalStart, intervalEnd],
  );
  const compareAligned =
    compareView !== undefined && alignedForComparison(view, compareView);
  const compareRows = useMemo(
    () =>
      INVERSE_DYNAMICS_JOINTS.map((joint) => {
        const left = channelOfInverseDynamics(view, joint.momentQuantityId)?.values;
        const right =
          compareView === undefined
            ? undefined
            : channelOfInverseDynamics(compareView, joint.momentQuantityId)?.values;
        return {
          joint,
          maximumDifference: compareAligned ? maxAbsDifference(left, right) : null,
        };
      }),
    [view, compareView, compareAligned],
  );
  const comparePlotSeries = useMemo<PlotSeries[]>(() => {
    const left = channelOfInverseDynamics(view, selectedJoint.momentQuantityId);
    const right =
      compareView === undefined
        ? undefined
        : channelOfInverseDynamics(compareView, selectedJoint.momentQuantityId);
    const series: PlotSeries[] = [
      {
        key: "current",
        label: "Selected run",
        values: left === undefined ? undefined : Float64Array.from(left.values),
        color: PIGMENTS[0] ?? "var(--dy-ink)",
      },
    ];
    if (right !== undefined && compareAligned) {
      series.push({
        key: "compare",
        label: `Compare ${compareView?.run_id ?? "run"}`,
        values: Float64Array.from(right.values),
        color: PIGMENTS[1] ?? "var(--dy-ink)",
        dashed: true,
      });
    }
    return series;
  }, [view, compareView, compareAligned, selectedJoint]);

  const csv = useMemo(() => {
    const columns = ["t", ...view.series.map((entry) => entry.name)];
    const lines = [columns.join(",")];
    for (let row = 0; row < view.rows; row += 1) {
      const cells = [formatNumber(row * view.sample_period_s, 6)];
      for (const entry of view.series) {
        cells.push(String(entry.values[row] ?? ""));
      }
      lines.push(cells.join(","));
    }
    return lines.join("\n") + "\n";
  }, [view]);

  const report = useMemo(() => {
    const lines = [
      `# OpenSim inverse-dynamics verified run report — ${view.run_id}`,
      "",
      `Claim: ${view.claim}`,
      `Limitations: ${view.limitations.join(" | ")}`,
      `Model: ${view.model.model_name} (${view.model.engine} ${view.model.engine_version})`,
      `Model sha256: ${view.model.model_sha256}`,
      `Metadata sha256: ${view.model.metadata_sha256}`,
      `Trajectory sha256: ${view.trajectory_sha256}`,
      `Execution evidence digest: ${view.execution_evidence_digest ?? "—"}`,
      `Derived evidence digest: ${view.derived_evidence_digest ?? "—"}`,
      "",
      "## Configuration",
      ...Object.entries(view.configuration).map(([key, value]) => `- ${key} = ${value}`),
      "",
      "## Kinematics & external loads",
      `- kinematics format = ${view.kinematics.format}; ${view.kinematics.rows} rows at ${view.kinematics.sample_rate_hz} Hz`,
      `- native kinematics angle unit = ${view.kinematics.native_angle_unit}; stored = ${view.kinematics.stored_angle_unit}; converted = ${String(view.kinematics.angles_converted_to_radians)}`,
      `- external loads = ${view.external_loads.name} on ${view.external_loads.applied_to_body} expressed in ${view.external_loads.force_expressed_in_body} at ${view.external_loads.point_expressed_in_body} CoP`,
      `- applied CoP x-offset = ${view.external_loads.applied_cop_offset_x_m} m`,
      `- differentiation = ${view.differentiation.method}@${view.differentiation.method_version}; filter = ${view.differentiation.filter_policy}`,
      `- calibration = ${view.calibration.method}@${view.calibration.method_version}; transform = ${view.calibration.transform}`,
      `- solver = ${view.solver.solver}; precision = ${view.solver.precision}; ${view.solver.claim_boundary}`,
      `- peak OpenSim–analytical moment residual = ${view.summary.moment_residual_max_nm.toExponential(3)} N*m`,
      `- synchronization time error = ${view.summary.synchronization_time_error_max_s.toExponential(3)} s`,
      `- peak kinetic energy = ${formatNumber(view.summary.kinetic_energy_max_j, 4)} J`,
      "",
      "## Canonical channels (current frame)",
      ...INVERSE_DYNAMICS_JOINTS.map((joint) => {
        const state = jointStateAt(view, joint, frame);
        return `- ${joint.label}: angle ${formatNumber(state.angleRad, 4)} rad; moment ${formatNumber(state.momentNm, 4)} N*m; power ${formatNumber(state.powerW, 4)} W; residual ${state.residualNm === null ? "—" : state.residualNm.toExponential(2)} N*m`;
      }),
      "",
      "## Interval",
      `- [${intervalStart}, ${intervalEnd}] s`,
      ...intervalRows.map(({ joint, stats }) =>
        stats === null
          ? `- ${joint.label}: no samples in interval`
          : `- ${joint.label} moment: min ${formatNumber(stats.min, 4)} N*m; max ${formatNumber(stats.max, 4)} N*m; mean ${formatNumber(stats.mean, 4)} N*m; peak-to-peak ${formatNumber(stats.peak_to_peak, 4)} N*m; impulse ${formatNumber(stats.impulse, 4)} N*m*s`,
      ),
    ];
    if (compareView !== undefined && compareAligned) {
      lines.push("", `## Comparison with ${compareView.run_id}`);
      for (const { joint, maximumDifference } of compareRows) {
        lines.push(
          `- ${joint.label} moment max |difference| = ${maximumDifference === null ? "—" : maximumDifference.toExponential(3)} N*m`,
        );
      }
    }
    if (evidence !== undefined) {
      lines.push("", "## Verification checks");
      for (const check of evidence.verification) {
        lines.push(
          `- ${check.check_id}: ${check.status} (value ${check.value ?? "—"}, tolerance ${check.tolerance ?? "—"} ${check.unit})`,
        );
      }
      lines.push("", "## Benchmark metrics");
      for (const metric of evidence.metrics) {
        lines.push(
          `- ${metric.metric_id}: ${metric.status} (value ${metric.value ?? "—"} ${metric.unit})`,
        );
      }
      lines.push("", "## Adapter checks");
      for (const check of evidence.adapter_checks) {
        lines.push(
          `- ${check.criterion_id}: ${check.status} (value ${check.value ?? "—"} ${check.unit}, bound ${check.bound})`,
        );
      }
    }
    return lines.join("\n") + "\n";
  }, [
    view,
    evidence,
    frame,
    intervalStart,
    intervalEnd,
    intervalRows,
    compareView,
    compareAligned,
    compareRows,
  ]);

  const downloadReport = () =>
    downloadFile(`${view.run_id}-inverse-dynamics-report.md`, report, "text/markdown;charset=utf-8");
  const downloadCsv = () =>
    downloadFile(`${view.run_id}-inverse-dynamics.csv`, csv, "text/csv;charset=utf-8");

  return (
    <>
      <div className="lab-opensim-grid">
        <section className="lab-card lab-opensim-stage-card" aria-labelledby="id-stage-title">
          <h2 id="id-stage-title" className="lab-card-title lab-display">
            Model, motion &amp; external wrench preview
          </h2>
          <p className="lab-marginal">
            {view.model.engine} {view.model.engine_version} · model{" "}
            {shortDigest(view.model.model_sha256, 12)}… · frame {frame + 1}/{view.rows} ·{" "}
            {formatNumber(time, 2)} s · CoP x-offset{" "}
            {formatNumber(view.external_loads.applied_cop_offset_x_m, 4)} m
          </p>
          <div className="lab-opensim-stage-controls">
            <button
              type="button"
              className="lab-link-button"
              onClick={() => setYaw((v) => v - 0.25)}
              aria-label="Rotate preview left"
            >
              Rotate −
            </button>
            <button
              type="button"
              className="lab-link-button"
              onClick={() => setYaw((v) => v + 0.25)}
              aria-label="Rotate preview right"
            >
              Rotate +
            </button>
            <button
              type="button"
              className="lab-link-button"
              onClick={() => setPitch((v) => Math.max(-1.2, v - 0.15))}
              aria-label="Tilt preview up"
            >
              Tilt −
            </button>
            <button
              type="button"
              className="lab-link-button"
              onClick={() => setPitch((v) => Math.min(1.2, v + 0.15))}
              aria-label="Tilt preview down"
            >
              Tilt +
            </button>
            <button
              type="button"
              className="lab-link-button"
              onClick={() => setZoom((v) => Math.max(0.6, v - 0.15))}
              aria-label="Zoom out"
            >
              Zoom −
            </button>
            <button
              type="button"
              className="lab-link-button"
              onClick={() => setZoom((v) => Math.min(1.8, v + 0.15))}
              aria-label="Zoom in"
            >
              Zoom +
            </button>
            <button
              type="button"
              className="lab-link-button"
              onClick={() => {
                setYaw(-0.6);
                setPitch(0.25);
                setZoom(1);
              }}
            >
              Reset view
            </button>
          </div>
          <svg
            className="lab-opensim-stage lab-id-stage"
            viewBox="0 0 500 480"
            role="img"
            aria-label="3D preview of the OpenSim inverse-dynamics planar leg, external force and net joint moments"
            onPointerDown={(event) => {
              event.currentTarget.setPointerCapture(event.pointerId);
            }}
            onPointerMove={drag}
          >
            <defs>
              <pattern id="id-grid" width="40" height="40" patternUnits="userSpaceOnUse">
                <path
                  d="M 40 0 L 0 0 0 40"
                  fill="none"
                  stroke="var(--dy-rule, #d8d2c4)"
                  strokeWidth="0.5"
                />
              </pattern>
              <marker
                id="id-force-arrow"
                viewBox="0 0 10 10"
                refX="8"
                refY="5"
                markerWidth="6"
                markerHeight="6"
                orient="auto-start-reverse"
              >
                <path d="M 0 0 L 10 5 L 0 10 z" fill="var(--dy-sanguine, #a43d33)" />
              </marker>
            </defs>
            <rect x="0" y="0" width="500" height="480" fill="url(#id-grid)" opacity="0.35" />
            <g className="lab-opensim-floor">
              {[-1, -0.5, 0, 0.5, 1].map((x) => (
                <g key={`id-gx-${x}`}>
                  {line(
                    toSvg([x, 0, -0.6]),
                    toSvg([x, 0, 0.6]),
                    "lab-opensim-floor-line",
                    `id-floor-x-${x}`,
                  )}
                </g>
              ))}
              {[-0.6, -0.3, 0, 0.3, 0.6].map((z) => (
                <g key={`id-gz-${z}`}>
                  {line(
                    toSvg([-1, 0, z]),
                    toSvg([1, 0, z]),
                    "lab-opensim-floor-line",
                    `id-floor-z-${z}`,
                  )}
                </g>
              ))}
            </g>
            <g className="lab-opensim-bones">
              {line(hip, knee, "lab-opensim-bone", "id-thigh")}
              {line(knee, ankle, "lab-opensim-bone", "id-shank")}
              {line(ankle, toe, "lab-opensim-bone", "id-foot-toe")}
              {line(ankle, heel, "lab-opensim-bone", "id-foot-heel")}
            </g>
            <g className="lab-opensim-markers">
              {skeleton.markers.map((marker) => {
                const point = toSvg(marker.model);
                return point === null ? null : (
                  <circle
                    key={marker.name}
                    className="lab-opensim-model-marker"
                    data-marker={marker.name}
                    cx={point.sx}
                    cy={point.sy}
                    r={2.8}
                  />
                );
              })}
            </g>
            <g className="lab-id-force-layer">
              {copPoint !== null && forceTip !== null ? (
                <>
                  <line
                    className="lab-id-force"
                    x1={copPoint.sx}
                    y1={copPoint.sy}
                    x2={forceTip.sx}
                    y2={forceTip.sy}
                    markerEnd="url(#id-force-arrow)"
                  />
                  <circle
                    className="lab-id-cop"
                    cx={copPoint.sx}
                    cy={copPoint.sy}
                    r={4}
                    data-cop="applied"
                  />
                </>
              ) : null}
            </g>
            <g className="lab-id-joint-labels">
              {jointStates.map(({ joint, state }) => {
                const point = jointLabelPoint(joint.key);
                if (point === null || state.momentNm === null) return null;
                return (
                  <text
                    key={joint.key}
                    x={point.sx + 7}
                    y={point.sy - 7}
                    className="lab-id-joint-label"
                    data-selected={joint.key === selectedJointKey}
                  >
                    {joint.short} {formatNumber(state.momentNm, 2)} N·m
                  </text>
                );
              })}
            </g>
            <text x="16" y="26" className="lab-opensim-legend">
              circles: model markers · arrow: applied ground force at CoP · labels: canonical net moments
            </text>
            <text x="16" y="44" className="lab-opensim-legend">
              F ({formatNumber(forceX, 1)}, {formatNumber(forceY, 1)}, {formatNumber(forceZ, 1)}) N · |F|{" "}
              {formatNumber(currentForceMagnitude, 1)} N · Mz {formatNumber(torqueZ, 2)} N·m
            </text>
          </svg>
          <div className="lab-opensim-playback" role="group" aria-label="Inverse-dynamics playback">
            <button type="button" className="lab-action" onClick={togglePlay}>
              {playing ? "Pause" : "Play"}
            </button>
            <button type="button" className="lab-action" onClick={() => stepFrame(-1)}>
              Step −
            </button>
            <button type="button" className="lab-action" onClick={() => stepFrame(1)}>
              Step +
            </button>
            <button
              type="button"
              className="lab-action"
              onClick={() => {
                pause();
                seek(0);
              }}
            >
              Reset time
            </button>
            <div
              className="lab-opensim-scrubber"
              role="slider"
              aria-label="Inverse-dynamics sample time"
              aria-valuemin={0}
              aria-valuemax={view.duration_s}
              aria-valuenow={time}
              tabIndex={0}
              onPointerDown={(event) => {
                event.currentTarget.setPointerCapture(event.pointerId);
                seekFromBar(event);
              }}
              onPointerMove={(event) => {
                if (event.currentTarget.hasPointerCapture(event.pointerId)) {
                  seekFromBar(event);
                }
              }}
            >
              <span style={{ width: `${(time / Math.max(view.duration_s, 1e-9)) * 100}%` }} />
            </div>
          </div>
          <div className="lab-id-joint-select" role="group" aria-label="Joint inspector selection">
            {INVERSE_DYNAMICS_JOINTS.map((joint) => (
              <button
                key={joint.key}
                type="button"
                className="lab-link-button"
                aria-pressed={selectedJointKey === joint.key}
                onClick={() => setSelectedJointKey(joint.key)}
              >
                {joint.label}
              </button>
            ))}
          </div>
          <table
            className="lab-table lab-compact-table"
            aria-label={`Joint inspector at ${formatNumber(time, 2)} s`}
          >
            <caption>
              Joint inspector · {selectedJoint.label} · frame {frame + 1}/{view.rows} ·{" "}
              {formatNumber(time, 2)} s
            </caption>
            <thead>
              <tr>
                <th scope="col">Quantity</th>
                <th scope="col" className="num">
                  Value
                </th>
                <th scope="col">Unit</th>
              </tr>
            </thead>
            <tbody>
              <tr>
                <th scope="row">Canonical angle</th>
                <td className="num">{formatNumber(selectedState.angleRad, 4)}</td>
                <td>rad ({formatNumber(selectedState.angleRad === null ? null : (selectedState.angleRad * 180) / Math.PI, 2)}°)</td>
              </tr>
              <tr>
                <th scope="row">Angular speed</th>
                <td className="num">{formatNumber(selectedState.rateRadS, 4)}</td>
                <td>rad/s</td>
              </tr>
              <tr>
                <th scope="row">Angular acceleration</th>
                <td className="num">{formatNumber(selectedState.accelerationRadS2, 4)}</td>
                <td>rad/s²</td>
              </tr>
              <tr>
                <th scope="row">Net generalized moment</th>
                <td className="num">{formatNumber(selectedState.momentNm, 4)}</td>
                <td>N·m</td>
              </tr>
              <tr>
                <th scope="row">Net generalized power</th>
                <td className="num">{formatNumber(selectedState.powerW, 4)}</td>
                <td>W</td>
              </tr>
              <tr>
                <th scope="row">Moment verification residual</th>
                <td className="num">
                  {selectedState.residualNm === null
                    ? "—"
                    : selectedState.residualNm.toExponential(3)}
                </td>
                <td>N·m</td>
              </tr>
            </tbody>
          </table>
          <p className="lab-marginal">
            Canonical signs: hip and ankle identity; knee angle, moment and angular speed are the negated native
            OpenSim coordinate. Net moments only; no muscle-force or joint-contact decomposition is claimed.
          </p>
        </section>

        <section className="lab-card lab-opensim-plots" aria-labelledby="id-plots-title">
          <h2 id="id-plots-title" className="lab-card-title lab-display">
            Synchronized motion, moments &amp; loads
          </h2>
          <p className="lab-marginal">
            Every channel is a verified canonical column of this sealed run; click a plot to seek all panes. Native
            time-series export contains the complete synchronized sample table.
          </p>
          <div className="lab-opensim-plot-grid">
            <Plot
              title="Canonical joint angles"
              unit="rad"
              t={t}
              series={jointSeries}
              spans={ZERO_SPANS}
              duration={view.duration_s}
              digits={3}
              note="3 canonical channels from the verified inverse-dynamics run"
            />
            <Plot
              title="Canonical net generalized moments"
              unit="N·m"
              t={t}
              series={momentSeries}
              spans={ZERO_SPANS}
              duration={view.duration_s}
              digits={3}
              note="net generalized joint moments conjugate to canonical flexion/dorsiflexion"
            />
            <Plot
              title="Ground-reaction force"
              unit="N"
              t={t}
              series={forceSeries}
              spans={ZERO_SPANS}
              duration={view.duration_s}
              digits={2}
              note="external force applied to the foot in the OpenSim ground frame"
            />
            <Plot
              title="Total kinetic energy"
              unit="J"
              t={t}
              series={kineticSeries}
              spans={ZERO_SPANS}
              duration={view.duration_s}
              digits={3}
              note="translational and rotational kinetic energy of the three planar segments"
            />
            <Plot
              title="OpenSim–analytical moment residual"
              unit="N·m"
              t={t}
              series={residualSeries}
              spans={ZERO_SPANS}
              duration={view.duration_s}
              digits={2}
              bound={{
                value: Math.max(view.summary.moment_residual_max_nm, 1e-6),
                label: `observed peak ${view.summary.moment_residual_max_nm.toExponential(3)} N·m`,
              }}
              note="largest absolute difference over the three joints from the independent multibody oracle"
            />
          </div>
        </section>
      </div>

      <div className="lab-opensim-grid">
        <section className="lab-card" aria-labelledby="id-interval-title">
          <h2 id="id-interval-title" className="lab-card-title lab-display">
            Interval statistics
          </h2>
          <p className="lab-marginal">
            Statistics over the selected interval on the declared {view.kinematics.sample_rate_hz} Hz verified sample
            grid; impulse is trapezoidal ∫ moment dt.
          </p>
          <div className="lab-id-interval-controls">
            <label className="lab-field">
              <span>Interval start (s)</span>
              <input
                type="number"
                min={0}
                max={view.duration_s}
                step={view.sample_period_s}
                value={intervalStart}
                onChange={(event) => {
                  const next = Number(event.target.value);
                  if (Number.isFinite(next)) {
                    setIntervalStart(Math.min(Math.max(0, next), view.duration_s));
                  }
                }}
              />
            </label>
            <label className="lab-field">
              <span>Interval end (s)</span>
              <input
                type="number"
                min={0}
                max={view.duration_s}
                step={view.sample_period_s}
                value={intervalEnd}
                onChange={(event) => {
                  const next = Number(event.target.value);
                  if (Number.isFinite(next)) {
                    setIntervalEnd(Math.min(Math.max(0, next), view.duration_s));
                  }
                }}
              />
            </label>
            <button
              type="button"
              className="lab-action"
              onClick={() => {
                setIntervalStart(0);
                setIntervalEnd(view.duration_s);
              }}
            >
              Whole trial
            </button>
          </div>
          {intervalStart > intervalEnd ? (
            <p className="lab-refusal" role="alert">
              The interval start must precede its end.
            </p>
          ) : (
            <table className="lab-table lab-compact-table" aria-label="Interval moment statistics">
              <thead>
                <tr>
                  <th scope="col">Joint moment</th>
                  <th scope="col" className="num">
                    Min (N·m)
                  </th>
                  <th scope="col" className="num">
                    Max (N·m)
                  </th>
                  <th scope="col" className="num">
                    Mean (N·m)
                  </th>
                  <th scope="col" className="num">
                    Peak-to-peak (N·m)
                  </th>
                  <th scope="col" className="num">
                    Impulse (N·m·s)
                  </th>
                </tr>
              </thead>
              <tbody>
                {intervalRows.map(({ joint, stats }) => (
                  <tr key={joint.key}>
                    <th scope="row">{joint.label}</th>
                    {stats === null ? (
                      <td colSpan={5}>no samples in the selected interval</td>
                    ) : (
                      <>
                        <td className="num">{formatNumber(stats.min, 3)}</td>
                        <td className="num">{formatNumber(stats.max, 3)}</td>
                        <td className="num">{formatNumber(stats.mean, 3)}</td>
                        <td className="num">{formatNumber(stats.peak_to_peak, 3)}</td>
                        <td className="num">{formatNumber(stats.impulse, 3)}</td>
                      </>
                    )}
                  </tr>
                ))}
              </tbody>
            </table>
          )}

          <h2 className="lab-card-title lab-display lab-id-subtitle" id="id-compare-title">
            Comparison with another verified run
          </h2>
          {otherRuns.length === 0 ? (
            <p className="lab-note">
              Run a second verified inverse-dynamics configuration (for example another CoP x-offset preset) to
              compare synchronized net moments.
            </p>
          ) : (
            <>
              <div className="lab-opensim-select">
                <label className="lab-field">
                  <span>Comparison run</span>
                  <select
                    aria-label="Comparison run"
                    value={compareId ?? ""}
                    onChange={(event) => setCompareChoice(event.target.value)}
                  >
                    {otherRuns.map((run) => (
                      <option key={run.run_id} value={run.run_id}>
                        {run.run_id} · {run.case_id || "run"}
                      </option>
                    ))}
                  </select>
                </label>
              </div>
              {compareQuery.isError ? (
                <p className="lab-refusal" role="alert">
                  The comparison run could not be read: {describeError(compareQuery.error)}
                </p>
              ) : compareView === undefined ? (
                <p className="lab-marginal">reading the comparison run…</p>
              ) : !compareAligned ? (
                <p className="lab-refusal" role="alert">
                  The comparison run is not aligned on the same sample grid and duration; no interpolated difference is
                  shown.
                </p>
              ) : (
                <>
                  <div className="lab-opensim-plot-grid">
                    <Plot
                      title={`Comparison · ${selectedJoint.label} net moment`}
                      unit="N·m"
                      t={t}
                      series={comparePlotSeries}
                      spans={ZERO_SPANS}
                      duration={view.duration_s}
                      digits={3}
                      note={`${view.run_id} versus ${compareView.run_id} on the common verified grid`}
                    />
                  </div>
                  <table className="lab-table lab-compact-table" aria-label="Comparison model and moments">
                    <caption>
                      Selected {view.run_id} · compare {compareView.run_id}
                    </caption>
                    <thead>
                      <tr>
                        <th scope="col">Item</th>
                        <th scope="col" className="num">
                          Selected
                        </th>
                        <th scope="col" className="num">
                          Compare
                        </th>
                        <th scope="col" className="num">
                          Max |difference|
                        </th>
                      </tr>
                    </thead>
                    <tbody>
                      <tr>
                        <th scope="row">Applied CoP x-offset (m)</th>
                        <td className="num">{formatNumber(view.external_loads.applied_cop_offset_x_m, 4)}</td>
                        <td className="num">{formatNumber(compareView.external_loads.applied_cop_offset_x_m, 4)}</td>
                        <td className="num">—</td>
                      </tr>
                      {compareRows.map(({ joint, maximumDifference }) => (
                        <tr key={joint.key}>
                          <th scope="row">{joint.label} net moment (N·m)</th>
                          <td className="num">
                            {formatNumber(
                              channelOfInverseDynamics(view, joint.momentQuantityId)?.values[frame] ?? null,
                              3,
                            )}
                          </td>
                          <td className="num">
                            {formatNumber(
                              channelOfInverseDynamics(compareView, joint.momentQuantityId)?.values[frame] ?? null,
                              3,
                            )}
                          </td>
                          <td className="num">
                            {maximumDifference === null ? "—" : maximumDifference.toExponential(3)}
                          </td>
                        </tr>
                      ))}
                    </tbody>
                  </table>
                  <p className="lab-marginal">
                    Maximum absolute difference over the whole synchronized trial from the canonical moment columns;
                    no empirical or causal claim is implied by a difference between configurations.
                  </p>
                </>
              )}
            </>
          )}
        </section>

        <section className="lab-card" aria-labelledby="id-model-title">
          <h2 id="id-model-title" className="lab-card-title lab-display">
            Model, inputs, differentiation &amp; calculation provenance
          </h2>
          <dl className="lab-facts">
            <div>
              <dt>Model</dt>
              <dd>
                {view.model.model_name} · {view.model.engine} {view.model.engine_version}
                <small>
                  source {shortDigest(view.model.model_sha256, 12)}… · metadata{" "}
                  {shortDigest(view.model.metadata_sha256, 12)}…
                </small>
              </dd>
            </div>
            <div>
              <dt>Kinematics input</dt>
              <dd>
                {view.kinematics.format} · {view.kinematics.rows} rows at {view.kinematics.sample_rate_hz} Hz · native{" "}
                {view.kinematics.native_angle_unit} → stored {view.kinematics.stored_angle_unit}
                <small>columns: {view.kinematics.coordinates.join(", ")}</small>
              </dd>
            </div>
            <div>
              <dt>External load application</dt>
              <dd>
                {view.external_loads.name} on {view.external_loads.applied_to_body} · force in{" "}
                {view.external_loads.force_expressed_in_body} · point in {view.external_loads.point_expressed_in_body}
                <small>
                  {view.external_loads.force_identifier} / {view.external_loads.point_identifier} /{" "}
                  {view.external_loads.torque_identifier} · applied CoP x-offset{" "}
                  {formatNumber(view.external_loads.applied_cop_offset_x_m, 4)} m
                </small>
              </dd>
            </div>
            <div>
              <dt>Differentiation &amp; filtering</dt>
              <dd>
                {view.differentiation.method}@{view.differentiation.method_version} · filter{" "}
                {view.differentiation.filter_policy}
                <small>
                  declared uniform-grid method on {view.differentiation.sample_period_s} s samples; calibration{" "}
                  {view.calibration.method}@{view.calibration.method_version} ({view.calibration.transform})
                </small>
              </dd>
            </div>
            <div>
              <dt>Solver &amp; claim boundary</dt>
              <dd>
                {view.solver.solver} · {view.solver.precision} · {view.solver.applied_loads}
                <small>{view.solver.claim_boundary}</small>
              </dd>
            </div>
            <div>
              <dt>Verification summary</dt>
              <dd>
                moment residual ≤ {view.summary.moment_residual_max_nm.toExponential(3)} N·m · synchronization error{" "}
                {view.summary.synchronization_time_error_max_s.toExponential(3)} s · peak kinetic energy{" "}
                {formatNumber(view.summary.kinetic_energy_max_j, 4)} J
              </dd>
            </div>
          </dl>
          <p className="lab-marginal">
            execution seal {shortDigest(view.execution_evidence_digest ?? "", 16)} · derived seal{" "}
            {shortDigest(view.derived_evidence_digest ?? "", 16)} · trajectory{" "}
            {shortDigest(view.trajectory_sha256, 16)}
          </p>
          <p className="lab-study-question">{view.claim}</p>
          <ul className="lab-limitations">
            {view.limitations.map((limitation) => (
              <li key={limitation}>{limitation}</li>
            ))}
          </ul>
          {evidenceError !== undefined && evidenceError !== null ? (
            <p className="lab-refusal" role="alert">
              The evidence read model could not be read: {describeError(evidenceError)}
            </p>
          ) : evidence === undefined ? (
            <p className="lab-note">reading verification checks and metrics…</p>
          ) : (
            <>
              <h3 className="lab-rubric">Verification checks</h3>
              <CheckTable rows={toCheckRows(evidence.verification)} />
              <h3 className="lab-rubric">Benchmark metrics</h3>
              <CheckTable rows={toMetricRows(evidence.metrics)} />
              <h3 className="lab-rubric">Adapter checks</h3>
              <CheckTable rows={toAdapterRows(evidence.adapter_checks)} />
            </>
          )}
          <div className="lab-exec-actions">
            <button type="button" className="lab-action" onClick={() => onEvidence(view.run_id)}>
              Inspect full evidence
            </button>
            <button
              type="button"
              className="lab-action lab-action-primary"
              onClick={downloadReport}
            >
              Download verified report
            </button>
            <button type="button" className="lab-action" onClick={downloadCsv}>
              Download synchronized CSV
            </button>
          </div>
          <details className="lab-opensim-report">
            <summary>Show report text</summary>
            <pre>{report}</pre>
          </details>
        </section>
      </div>
    </>
  );
}

interface CheckRow {
  readonly id: string;
  readonly label: string;
  readonly value: string;
  readonly bound: string;
  readonly status: string;
}

function CheckTable({ rows }: { rows: readonly CheckRow[] }) {
  return (
    <table className="lab-table lab-compact-table" aria-label="Checks">
      <thead>
        <tr>
          <th scope="col">Check</th>
          <th scope="col" className="num">
            Value
          </th>
          <th scope="col">Status</th>
        </tr>
      </thead>
      <tbody>
        {rows.map((row) => (
          <tr key={row.id} data-status={row.status}>
            <th scope="row">
              {row.label}
              <small>{row.id}</small>
            </th>
            <td className="num">
              {row.value} <span className="unit">{row.bound}</span>
            </td>
            <td>
              <span className="lab-run-status" data-status={row.status}>
                {row.status}
              </span>
            </td>
          </tr>
        ))}
      </tbody>
    </table>
  );
}

function toCheckRows(
  checks: readonly RunEvidenceResponse["verification"][number][],
): CheckRow[] {
  return checks.map((check) => ({
    id: check.check_id,
    label: check.label,
    value: check.value === null ? "—" : check.value.toExponential(3),
    bound:
      check.tolerance === null ? check.unit : `≤ ${check.tolerance.toExponential(2)} ${check.unit}`,
    status: check.status,
  }));
}

function toMetricRows(metrics: readonly RunEvidenceResponse["metrics"][number][]): CheckRow[] {
  return metrics.map((metric) => ({
    id: metric.metric_id,
    label: metric.label,
    value: metric.value === null ? "—" : `${metric.value.toExponential(3)} ${metric.unit}`,
    bound:
      metric.operator === null || metric.threshold === null
        ? "reported"
        : `${metric.operator.replace(/_/g, " ")} ${metric.threshold} ${metric.unit}`,
    status: metric.status,
  }));
}

function toAdapterRows(checks: readonly AdapterCheckView[]): CheckRow[] {
  return checks.map((check) => ({
    id: check.criterion_id,
    label: check.label,
    value: check.value === null ? "—" : `${check.value.toExponential(3)} ${check.unit}`,
    bound: check.bound,
    status: check.status,
  }));
}
