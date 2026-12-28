/**
 * Folio VI · OpenSim: verified review of a workspace OpenSim scaling/inverse-kinematics run.
 *
 * Everything drawn here comes from two verified re-reads of the same sealed run: the
 * `opensim` read model (scaled model descriptor, canonical channels and synchronized geometry)
 * and the evidence read model (both seals, numerical verification, benchmark metrics and the
 * adapter's predeclared fit criteria). The 3D preview, plots and diagnostics share one playback
 * clock and one frozen sample table; the folio never runs a solver or reconstructs a model.
 */

import { useQuery } from "@tanstack/react-query";
import { useEffect, useMemo, useState, type PointerEvent as ReactPointerEvent } from "react";

import { ApiClientError } from "../api/errors";
import { runEvidenceOptions, runListOptions, runOpenSimOptions } from "../api/queries";
import type {
  AdapterCheckView,
  OpenSimRunResponse,
  RunEntry,
  RunEvidenceResponse,
  RunListResponse,
} from "../api/run-types";
import { useLabData } from "./data";
import { OPEN_SIM_REALIZATION_ID, channelOf, frameIndexAt, seriesOf } from "./kinematics";
import { Plot, type PlotSeries } from "./plot";
import { formatNumber, shortDigest } from "./series";
import { useLaboratoryStore } from "./store";

const PIGMENTS = ["var(--dy-gold, #b08938)", "var(--dy-lapis, #2f5d8a)", "var(--dy-sanguine, #a43d33)"];

function describeError(error: unknown): string {
  if (error instanceof ApiClientError) {
    return error.apiMessage ?? error.message;
  }
  return "The request could not be completed.";
}

function pointAt(
  view: OpenSimRunResponse,
  prefix: string,
  frame: number,
): readonly [number, number, number] | null {
  const x = seriesOf(view, `${prefix}.x`)?.[frame];
  const y = seriesOf(view, `${prefix}.y`)?.[frame];
  const z = seriesOf(view, `${prefix}.z`)?.[frame];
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

const ZERO_SPANS = [] as const;

export function OpenSimFolio() {
  const { client, workspaceId } = useLabData();
  const selectedRunId = useLaboratoryStore((state) => state.opensimRunId);
  const openOpenSim = useLaboratoryStore((state) => state.openOpenSim);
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
  const openSimRuns = useMemo(
    () => runs.filter((run) => run.realization_id === OPEN_SIM_REALIZATION_ID),
    [runs],
  );
  const selectedId =
    selectedRunId !== null && openSimRuns.some((run) => run.run_id === selectedRunId)
      ? selectedRunId
      : (openSimRuns[0]?.run_id ?? null);
  const selectedRun = openSimRuns.find((run) => run.run_id === selectedId) ?? null;
  const viewQuery = useQuery({
    ...(workspaceId !== null && selectedId !== null
      ? runOpenSimOptions(client, workspaceId, selectedId)
      : {
          queryKey: ["api", "workspace", "none", "runs", "none", "opensim"] as const,
          queryFn: (): Promise<OpenSimRunResponse> => Promise.reject(new Error("no OpenSim run")),
          enabled: false,
        }),
    enabled: workspaceId !== null && selectedId !== null && selectedRun?.status === "verified",
  });
  const evidenceQuery = useQuery({
    ...(workspaceId !== null && selectedId !== null
      ? runEvidenceOptions(client, workspaceId, selectedId)
      : {
          queryKey: ["api", "workspace", "none", "runs", "none", "evidence"] as const,
          queryFn: (): Promise<RunEvidenceResponse> => Promise.reject(new Error("no OpenSim run")),
          enabled: false,
        }),
    enabled: workspaceId !== null && selectedId !== null,
  });

  const view = viewQuery.data;
  // Keep the shared laboratory clock on this verified run's timebase.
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
          <p>Open a workspace with an OpenSim scaling/IK study to inspect its verified runs.</p>
        </section>
      </div>
    );
  }

  const openEvidence = (runId: string) => {
    inspectEvidence(runId);
    setFolio("record");
  };

  return (
    <div className="lab-folio lab-opensim">
      <section className="lab-card lab-opensim-header" aria-labelledby="opensim-title">
        <h2 id="opensim-title" className="lab-card-title lab-display">
          OpenSim · model scaling &amp; inverse kinematics
        </h2>
        <p className="lab-marginal">
          Verified reopen: both seals and provenance are re-checked on every read. Real OpenSim 4.6 ScaleTool and
          InverseKinematicsTool execution; synthetic planar fixture; not human motion and not empirical validation.
        </p>
        <div className="lab-opensim-select">
          <label className="lab-field">
            <span>Verified OpenSim run</span>
            <select
              aria-label="Verified OpenSim run"
              value={selectedId ?? ""}
              onChange={(event) => openOpenSim(event.target.value === "" ? null : event.target.value)}
            >
              {openSimRuns.map((run) => (
                <option key={run.run_id} value={run.run_id}>
                  {run.run_id} · {run.case_id || "run"} · {run.status}
                </option>
              ))}
            </select>
          </label>
          {selectedRun !== null ? (
            <button type="button" className="lab-action" onClick={() => openEvidence(selectedRun.run_id)}>
              Evidence folio
            </button>
          ) : null}
        </div>
        {openSimRuns.length === 0 ? (
          <p className="lab-note">
            No verified OpenSim run of this workspace yet. Run the OpenSim scaling and inverse-kinematics study in
            Study &amp; Runs.
          </p>
        ) : null}
        {runsQuery.isError ? (
          <p className="lab-refusal" role="alert">
            The workspace runs could not be read: {describeError(runsQuery.error)}
          </p>
        ) : null}
        {selectedRun !== null && selectedRun.status !== "verified" ? (
          <p className="lab-note">The selected run is {selectedRun.status}; only verified runs are shown here.</p>
        ) : null}
      </section>

      {selectedId !== null && selectedRun?.status === "verified" && viewQuery.isError ? (
        <section className="lab-card" role="alert">
          <p className="lab-refusal">The OpenSim run view could not be read: {describeError(viewQuery.error)}</p>
        </section>
      ) : null}
      {view !== undefined ? (
        <VerifiedOpenSimView
          view={view}
          evidence={evidenceQuery.data}
          evidenceError={evidenceQuery.error}
          onEvidence={openEvidence}
        />
      ) : selectedId !== null && selectedRun?.status === "verified" ? (
        <section className="lab-card" aria-busy="true">
          <p className="lab-marginal">re-verifying seals and reading the OpenSim run view…</p>
        </section>
      ) : null}
    </div>
  );
}

function VerifiedOpenSimView({
  view,
  evidence,
  evidenceError,
  onEvidence,
}: {
  view: OpenSimRunResponse;
  evidence: RunEvidenceResponse | undefined;
  evidenceError: unknown;
  onEvidence: (runId: string) => void;
}) {
  const time = useLaboratoryStore((state) => state.time);
  const playing = useLaboratoryStore((state) => state.playing);
  const seek = useLaboratoryStore((state) => state.seek);
  const stepFrame = useLaboratoryStore((state) => state.stepFrame);
  const togglePlay = useLaboratoryStore((state) => state.togglePlay);
  const pause = useLaboratoryStore((state) => state.pause);
  const [yaw, setYaw] = useState(-0.6);
  const [pitch, setPitch] = useState(0.25);
  const [zoom, setZoom] = useState(1.0);

  const frame = frameIndexAt(time, view.sample_period_s, view.rows);
  const t = useMemo(
    () => Float64Array.from({ length: view.rows }, (_, index) => index * view.sample_period_s),
    [view.rows, view.sample_period_s],
  );
  const jointSeries = useMemo<PlotSeries[]>(
    () =>
      ["q.opensim.hip-flexion", "q.opensim.knee-flexion", "q.opensim.ankle-dorsiflexion"].map(
        (quantityId, index) => {
          const channel = channelOf(view, quantityId);
          return {
            key: quantityId,
            label: channel?.label ?? quantityId,
            values: channel === undefined ? undefined : Float64Array.from(channel.values),
            color: PIGMENTS[index % PIGMENTS.length] ?? "var(--dy-ink)",
          };
        },
      ),
    [view],
  );
  const rmsChannel = channelOf(view, "q.opensim.ik-marker-error-rms");
  const maxChannel = channelOf(view, "q.opensim.ik-marker-error-max");
  const rmsSeries = useMemo<PlotSeries[]>(
    () => [
      {
        key: "rms",
        label: "RMS marker residual",
        values: rmsChannel === undefined ? undefined : Float64Array.from(rmsChannel.values),
        color: PIGMENTS[2] ?? "var(--dy-ink)",
      },
    ],
    [rmsChannel],
  );
  const maxSeries = useMemo<PlotSeries[]>(
    () => [
      {
        key: "max",
        label: "Maximum marker residual",
        values: maxChannel === undefined ? undefined : Float64Array.from(maxChannel.values),
        color: PIGMENTS[0] ?? "var(--dy-ink)",
      },
    ],
    [maxChannel],
  );

  const skeleton = useMemo(() => {
    const bodies = view.model.bodies.map((body) => ({
      name: body.name,
      point: pointAt(view, `body.${body.name}.origin`, frame),
    }));
    const markers = view.model.markers.map((marker) => ({
      name: marker.name,
      model: pointAt(view, `marker.${marker.name}.model`, frame),
      measured: pointAt(view, `marker.${marker.name}.measured`, frame),
      error: seriesOf(view, `marker.${marker.name}.error`)?.[frame] ?? 0,
    }));
    return { bodies, markers };
  }, [view, frame]);

  const toSvg = (point: readonly [number, number, number] | null) =>
    point === null ? null : project(point, yaw, pitch, zoom);
  const line = (a: Projected | null, b: Projected | null, className: string, key: string) =>
    a === null || b === null ? null : (
      <line key={key} className={className} x1={a.sx} y1={a.sy} x2={b.sx} y2={b.sy} />
    );

  const bodyPoint = (name: string) => toSvg(skeleton.bodies.find((body) => body.name === name)?.point ?? null);
  const markerPoint = (name: string, kind: "model" | "measured") =>
    toSvg(skeleton.markers.find((marker) => marker.name === name)?.[kind] ?? null);
  const hip = bodyPoint("thigh");
  const knee = bodyPoint("shank");
  const ankle = bodyPoint("foot");
  const toe = markerPoint("toe", "model");
  const heel = markerPoint("heel", "model");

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

  const report = useMemo(() => {
    const lines = [
      `# OpenSim verified run report — ${view.run_id}`,
      "",
      `Claim: ${view.claim}`,
      `Limitations: ${view.limitations.join(" | ")}`,
      `Model: ${view.model.model_name} (${view.model.engine} ${view.model.engine_version})`,
      `Scaled model sha256: ${view.model.scaled_model_sha256}`,
      `Metadata sha256: ${view.model.metadata_sha256}`,
      `Trajectory sha256: ${view.trajectory_sha256}`,
      `Execution evidence digest: ${view.execution_evidence_digest ?? "—"}`,
      `Derived evidence digest: ${view.derived_evidence_digest ?? "—"}`,
      "",
      "## Configuration",
      ...Object.entries(view.configuration).map(([key, value]) => `- ${key} = ${value}`),
      "",
      "## Scaling",
      ...Object.entries(view.scaling.scale_factors).map(
        ([body, factors]) => `- ${body} scale = ${factors.map((factor) => formatNumber(factor, 4)).join(" × ")}`,
      ),
      `- largest marker-pair error = ${view.scaling.max_pair_error_m.toExponential(3)} m`,
      "",
      "## Inverse kinematics",
      `- solver = ${view.ik.solver}; accuracy = ${view.ik.accuracy}`,
      `- peak RMS marker residual = ${view.ik.max_rms_marker_error_m.toExponential(3)} m`,
      `- peak maximum marker residual = ${view.ik.max_max_marker_error_m.toExponential(3)} m`,
      `- samples = ${view.rows} at ${1 / view.sample_period_s} Hz over ${view.duration_s} s`,
    ];
    if (evidence !== undefined) {
      lines.push("", "## Verification checks");
      for (const check of evidence.verification) {
        lines.push(`- ${check.check_id}: ${check.status} (value ${check.value ?? "—"}, tolerance ${check.tolerance ?? "—"} ${check.unit})`);
      }
      lines.push("", "## Benchmark metrics");
      for (const metric of evidence.metrics) {
        lines.push(`- ${metric.metric_id}: ${metric.status} (value ${metric.value ?? "—"} ${metric.unit})`);
      }
      lines.push("", "## Adapter checks");
      for (const check of evidence.adapter_checks) {
        lines.push(`- ${check.criterion_id}: ${check.status} (value ${check.value ?? "—"} ${check.unit}, bound ${check.bound})`);
      }
    }
    return lines.join("\n") + "\n";
  }, [view, evidence]);

  const downloadReport = () => {
    const blob = new Blob([report], { type: "text/markdown;charset=utf-8" });
    const url = URL.createObjectURL(blob);
    const anchor = document.createElement("a");
    anchor.href = url;
    anchor.download = `${view.run_id}-opensim-report.md`;
    anchor.click();
    URL.revokeObjectURL(url);
  };

  const residualSeries = skeleton.markers.map((marker) => ({
    ...marker,
    residual: seriesOf(view, `marker.${marker.name}.error`)?.[frame] ?? null,
  }));

  return (
    <>
      <div className="lab-opensim-grid">
        <section className="lab-card lab-opensim-stage-card" aria-labelledby="opensim-stage-title">
          <h2 id="opensim-stage-title" className="lab-card-title lab-display">
            Scaled model &amp; IK preview
          </h2>
          <p className="lab-marginal">
            {view.model.engine} {view.model.engine_version} · scaled model {shortDigest(view.model.scaled_model_sha256, 12)}… ·
            frame {frame + 1}/{view.rows} · {formatNumber(time, 2)} s
          </p>
          <div className="lab-opensim-stage-controls">
            <button type="button" className="lab-link-button" onClick={() => setYaw((v) => v - 0.25)} aria-label="Rotate preview left">
              Rotate −
            </button>
            <button type="button" className="lab-link-button" onClick={() => setYaw((v) => v + 0.25)} aria-label="Rotate preview right">
              Rotate +
            </button>
            <button type="button" className="lab-link-button" onClick={() => setPitch((v) => Math.max(-1.2, v - 0.15))} aria-label="Tilt preview up">
              Tilt −
            </button>
            <button type="button" className="lab-link-button" onClick={() => setPitch((v) => Math.min(1.2, v + 0.15))} aria-label="Tilt preview down">
              Tilt +
            </button>
            <button type="button" className="lab-link-button" onClick={() => setZoom((v) => Math.max(0.6, v - 0.15))} aria-label="Zoom out">
              Zoom −
            </button>
            <button type="button" className="lab-link-button" onClick={() => setZoom((v) => Math.min(1.8, v + 0.15))} aria-label="Zoom in">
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
            className="lab-opensim-stage"
            viewBox="0 0 500 480"
            role="img"
            aria-label="3D preview of the scaled OpenSim planar leg and tracked markers"
            onPointerDown={(event) => {
              event.currentTarget.setPointerCapture(event.pointerId);
            }}
            onPointerMove={drag}
          >
            <defs>
              <pattern id="opensim-grid" width="40" height="40" patternUnits="userSpaceOnUse">
                <path d="M 40 0 L 0 0 0 40" fill="none" stroke="var(--dy-rule, #d8d2c4)" strokeWidth="0.5" />
              </pattern>
            </defs>
            <rect x="0" y="0" width="500" height="480" fill="url(#opensim-grid)" opacity="0.35" />
            <g className="lab-opensim-floor">
              {[-1, -0.5, 0, 0.5, 1].map((x) => (
                <g key={`gx-${x}`}>
                  {line(
                    toSvg([x, -0.9, -0.6]),
                    toSvg([x, -0.9, 0.6]),
                    "lab-opensim-floor-line",
                    `floor-x-${x}`,
                  )}
                </g>
              ))}
              {[-0.6, -0.3, 0, 0.3, 0.6].map((z) => (
                <g key={`gz-${z}`}>
                  {line(
                    toSvg([-1, -0.9, z]),
                    toSvg([1, -0.9, z]),
                    "lab-opensim-floor-line",
                    `floor-z-${z}`,
                  )}
                </g>
              ))}
            </g>
            <g className="lab-opensim-bones">
              {line(hip, knee, "lab-opensim-bone", "thigh")}
              {line(knee, ankle, "lab-opensim-bone", "shank")}
              {line(ankle, toe, "lab-opensim-bone", "foot-toe")}
              {line(ankle, heel, "lab-opensim-bone", "foot-heel")}
            </g>
            <g className="lab-opensim-markers">
              {residualSeries.map((marker) => {
                const modelPoint = toSvg(marker.model);
                const measuredPoint = toSvg(marker.measured);
                return (
                  <g key={marker.name} data-marker={marker.name}>
                    {modelPoint !== null && measuredPoint !== null ? (
                      <line
                        className="lab-opensim-residual"
                        x1={modelPoint.sx}
                        y1={modelPoint.sy}
                        x2={measuredPoint.sx}
                        y2={measuredPoint.sy}
                      />
                    ) : null}
                    {modelPoint !== null ? (
                      <circle className="lab-opensim-model-marker" cx={modelPoint.sx} cy={modelPoint.sy} r={3.2} />
                    ) : null}
                    {measuredPoint !== null ? (
                      <rect
                        className="lab-opensim-measured-marker"
                        x={measuredPoint.sx - 3}
                        y={measuredPoint.sy - 3}
                        width={6}
                        height={6}
                      />
                    ) : null}
                  </g>
                );
              })}
            </g>
            <text x="16" y="26" className="lab-opensim-legend">
              circles: OpenSim model markers · squares: measured TRC markers · lines: residual
            </text>
          </svg>
          <div className="lab-opensim-playback" role="group" aria-label="OpenSim playback">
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
              aria-label="OpenSim sample time"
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
          <table className="lab-table lab-compact-table" aria-label="Marker residuals at the current frame">
            <thead>
              <tr>
                <th scope="col">Marker</th>
                <th scope="col" className="num">
                  Residual (m)
                </th>
              </tr>
            </thead>
            <tbody>
              {residualSeries.map((marker) => (
                <tr key={marker.name}>
                  <th scope="row">{marker.name}</th>
                  <td className="num">
                    {marker.residual === null ? "—" : marker.residual.toExponential(2)}
                  </td>
                </tr>
              ))}
            </tbody>
          </table>
        </section>

        <section className="lab-card lab-opensim-plots" aria-labelledby="opensim-plots-title">
          <h2 id="opensim-plots-title" className="lab-card-title lab-display">
            Synchronized kinematics &amp; residuals
          </h2>
          <p className="lab-marginal">
            Canonical signs: knee flexion is the negated native OpenSim coordinate; hip flexion and ankle dorsiflexion
            are identity transforms. Click a plot to seek all panes.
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
              note="3 canonical channels from the verified OpenSim run"
            />
            <Plot
              title="IK marker residual RMS"
              unit="m"
              t={t}
              series={rmsSeries}
              spans={ZERO_SPANS}
              duration={view.duration_s}
              digits={5}
              bound={{ value: 0.01, label: "predeclared RMS bound 0.01 m" }}
              note="peak per-frame RMS residual over the eight markers"
            />
            <Plot
              title="IK marker residual maximum"
              unit="m"
              t={t}
              series={maxSeries}
              spans={ZERO_SPANS}
              duration={view.duration_s}
              digits={5}
              bound={{ value: 0.02, label: "predeclared maximum bound 0.02 m" }}
              note="peak per-frame per-marker residual"
            />
          </div>
        </section>
      </div>

      <div className="lab-opensim-grid">
        <section className="lab-card" aria-labelledby="opensim-model-title">
          <h2 id="opensim-model-title" className="lab-card-title lab-display">
            Scaled model &amp; scaling diagnostics
          </h2>
          <dl className="lab-facts">
            <div>
              <dt>Model</dt>
              <dd>
                {view.model.model_name}
                <small>
                  source {shortDigest(view.model.model_sha256, 12)}… · scaled {shortDigest(view.model.scaled_model_sha256, 12)}…
                </small>
              </dd>
            </div>
            <div>
              <dt>Anthropometry / scale factors</dt>
              <dd>
                {view.model.bodies
                  .map(
                    (body) =>
                      `${body.name}: ${body.mass_kg.toFixed(1)} kg · scale ${body.scale_factors
                        .map((factor) => factor.toFixed(4))
                        .join("/")}`,
                  )
                  .join(" ; ")}
              </dd>
            </div>
            <div>
              <dt>Metadata</dt>
              <dd>
                {view.model.metadata_sha256}
                <small>units, frames, synchronization, missingness and limitations pinned with the run</small>
              </dd>
            </div>
            <div>
              <dt>IK solver</dt>
              <dd>
                {view.ik.solver} · accuracy {view.ik.accuracy} · native angles {view.ik.native_mot_angle_unit} → stored{" "}
                {view.ik.stored_angle_unit}
                <small>
                  peak RMS {view.ik.max_rms_marker_error_m.toExponential(3)} m · peak maximum{" "}
                  {view.ik.max_max_marker_error_m.toExponential(3)} m
                </small>
              </dd>
            </div>
          </dl>
          <table className="lab-table lab-compact-table" aria-label="Scaling measurements">
            <caption>Measurement-based scaling ({view.scaling.method})</caption>
            <thead>
              <tr>
                <th scope="col">Measurement</th>
                <th scope="col">Markers</th>
                <th scope="col" className="num">
                  Measured (m)
                </th>
                <th scope="col" className="num">
                  Scaled model (m)
                </th>
                <th scope="col" className="num">
                  Error (m)
                </th>
              </tr>
            </thead>
            <tbody>
              {view.scaling.measurements.map((measurement) => (
                <tr key={measurement.name}>
                  <th scope="row">{measurement.name}</th>
                  <td>{measurement.markers.join(" – ")}</td>
                  <td className="num">{formatNumber(measurement.measured_distance_m, 6)}</td>
                  <td className="num">{formatNumber(measurement.scaled_model_distance_m, 6)}</td>
                  <td className="num">{measurement.error_m.toExponential(2)}</td>
                </tr>
              ))}
            </tbody>
          </table>
          <p className="lab-marginal">
            largest marker-pair error {view.scaling.max_pair_error_m.toExponential(3)} m · largest scale-factor error{" "}
            {view.scaling.max_scale_factor_error.toExponential(3)}
          </p>
        </section>

        <section className="lab-card" aria-labelledby="opensim-evidence-title">
          <h2 id="opensim-evidence-title" className="lab-card-title lab-display">
            Verified reopen &amp; run report
          </h2>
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
              <h3 className="lab-rubric">Adapter fit criteria</h3>
              <CheckTable rows={toAdapterRows(evidence.adapter_checks)} />
            </>
          )}
          <div className="lab-exec-actions">
            <button type="button" className="lab-action" onClick={() => onEvidence(view.run_id)}>
              Inspect full evidence
            </button>
            <button type="button" className="lab-action lab-action-primary" onClick={downloadReport}>
              Download verified report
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

function toCheckRows(checks: readonly RunEvidenceResponse["verification"][number][]): CheckRow[] {
  return checks.map((check) => ({
    id: check.check_id,
    label: check.label,
    value: check.value === null ? "—" : check.value.toExponential(3),
    bound: check.tolerance === null ? check.unit : `≤ ${check.tolerance.toExponential(2)} ${check.unit}`,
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
