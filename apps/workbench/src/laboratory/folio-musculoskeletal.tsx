/**
 * Folio VIII · Musculoskeletal: verified review of a workspace OpenSim musculoskeletal run.
 *
 * Everything drawn here comes from verified re-reads of the same sealed run: the
 * `musculoskeletal` read model (declared muscle-actuated model, method versions, recruitment
 * assumptions, canonical estimated muscle force/activation and modeled joint reaction
 * channels, native muscle path/analysis geometry and diagnostic residuals) and the evidence
 * read model (both seals, numerical verification, benchmark metrics and predeclared checks).
 * The interactive 3D muscle preview, synchronized plots, muscle/joint inspector, interval
 * statistics and run comparison share one playback clock and one frozen sample table; the
 * folio never runs a solver or reconstructs a model. Estimated muscle forces and modeled
 * joint reactions are never presented as measured forces or net joint moments.
 */

import { useQuery } from "@tanstack/react-query";
import { useEffect, useMemo, useState, type PointerEvent as ReactPointerEvent } from "react";

import { ApiClientError } from "../api/errors";
import { runEvidenceOptions, runListOptions, runMusculoskeletalOptions } from "../api/queries";
import type {
  AdapterCheckView,
  OpenSimMusculoskeletalRunResponse,
  RunEntry,
  RunEvidenceResponse,
  RunListResponse,
} from "../api/run-types";
import { useLabData } from "./data";
import {
  MUSCULOSKELETAL_JOINTS,
  MUSCULOSKELETAL_MUSCLES,
  OPEN_SIM_MUSCULOSKELETAL_REALIZATION_ID,
  alignedForMusculoskeletalComparison,
  channelOfMusculoskeletal,
  intervalStats,
  jointStateAt,
  maxAbsDifference,
  muscleStateAt,
  seriesOfMusculoskeletal,
  type MusculoskeletalJointKey,
  type MusculoskeletalMuscleKey,
} from "./musculoskeletal";
import { Plot, type PlotSeries } from "./plot";
import { formatNumber, shortDigest } from "./series";
import { useLaboratoryStore } from "./store";

const PIGMENTS = [
  "#b08938",
  "#2f5d8a",
  "#a43d33",
  "#4f7a52",
  "#7a5a8c",
  "#b56b2d",
  "#506070",
  "#8c3b6b",
];
const ZERO_SPANS = [] as const;

function describeError(error: unknown): string {
  if (error instanceof ApiClientError) {
    return error.apiMessage ?? error.message;
  }
  return "The request could not be completed.";
}

function pointAt(
  view: OpenSimMusculoskeletalRunResponse,
  prefix: string,
  frame: number,
): readonly [number, number, number] | null {
  const x = seriesOfMusculoskeletal(view, `${prefix}.x`)?.[frame];
  const y = seriesOfMusculoskeletal(view, `${prefix}.y`)?.[frame];
  const z = seriesOfMusculoskeletal(view, `${prefix}.z`)?.[frame];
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

function muscleColor(activation: number | null): string {
  if (activation === null) {
    return "var(--dy-rule, #d8d2c4)";
  }
  const t = Math.min(1, Math.max(0, activation));
  const red = Math.round(176 + (164 - 176) * t);
  const green = Math.round(150 + (61 - 150) * t);
  const blue = Math.round(120 + (51 - 120) * t);
  return `rgb(${red}, ${green}, ${blue})`;
}

export function MusculoskeletalFolio() {
  const { client, workspaceId } = useLabData();
  const selectedRunId = useLaboratoryStore((state) => state.musculoskeletalRunId);
  const openMusculoskeletal = useLaboratoryStore((state) => state.openMusculoskeletal);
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
  const musculoskeletalRuns = useMemo(
    () => runs.filter((run) => run.realization_id === OPEN_SIM_MUSCULOSKELETAL_REALIZATION_ID),
    [runs],
  );
  const verifiedRuns = useMemo(
    () => musculoskeletalRuns.filter((run) => run.status === "verified"),
    [musculoskeletalRuns],
  );
  const selectedId =
    selectedRunId !== null && musculoskeletalRuns.some((run) => run.run_id === selectedRunId)
      ? selectedRunId
      : (verifiedRuns[0]?.run_id ?? musculoskeletalRuns[0]?.run_id ?? null);
  const selectedRun = musculoskeletalRuns.find((run) => run.run_id === selectedId) ?? null;
  const viewQuery = useQuery({
    ...(workspaceId !== null && selectedId !== null
      ? runMusculoskeletalOptions(client, workspaceId, selectedId)
      : {
          queryKey: ["api", "workspace", "none", "runs", "none", "musculoskeletal"] as const,
          queryFn: (): Promise<OpenSimMusculoskeletalRunResponse> =>
            Promise.reject(new Error("no musculoskeletal run")),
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
      <div className="lab-folio lab-opensim lab-id">
        <section className="lab-card">
          <h2 className="lab-card-title lab-display">No workspace is bound to the laboratory</h2>
          <p>Open a workspace with an OpenSim musculoskeletal study to inspect its verified runs.</p>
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
      <section className="lab-card lab-opensim-header" aria-labelledby="musculoskeletal-title">
        <h2 id="musculoskeletal-title" className="lab-card-title lab-display">
          Musculoskeletal · estimated muscle forces, activation &amp; modeled joint reactions
        </h2>
        <p className="lab-marginal">
          Verified reopen: both seals and provenance are re-checked on every read. Real OpenSim 4.6
          StaticOptimization, MuscleAnalysis and JointReaction on a declared synthetic eight-muscle
          planar leg with three reserve actuators. Estimated muscle forces and activations are
          model estimates, not measured forces or EMG and not net joint moments; modeled joint
          reactions are not measured joint contact forces.
        </p>
        <div className="lab-opensim-select">
          <label className="lab-field">
            <span>Verified musculoskeletal run</span>
            <select
              aria-label="Verified musculoskeletal run"
              value={selectedId ?? ""}
              onChange={(event) =>
                openMusculoskeletal(event.target.value === "" ? null : event.target.value)
              }
            >
              {musculoskeletalRuns.map((run) => (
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
        {musculoskeletalRuns.length === 0 ? (
          <p className="lab-note">
            No verified musculoskeletal run of this workspace yet. Run the OpenSim musculoskeletal
            study in Study &amp; Runs.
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
            The musculoskeletal run view could not be read: {describeError(viewQuery.error)}
          </p>
        </section>
      ) : null}
      {view !== undefined ? (
        <VerifiedMusculoskeletalView
          view={view}
          evidence={evidenceQuery.data}
          evidenceError={evidenceQuery.error}
          onEvidence={openEvidence}
          otherRuns={verifiedRuns.filter((run) => run.run_id !== view.run_id)}
        />
      ) : selectedId !== null && selectedRun?.status === "verified" ? (
        <section className="lab-card" aria-busy="true">
          <p className="lab-marginal">
            re-verifying seals and reading the musculoskeletal run view…
          </p>
        </section>
      ) : null}
    </div>
  );
}

function VerifiedMusculoskeletalView({
  view,
  evidence,
  evidenceError,
  onEvidence,
  otherRuns,
}: {
  view: OpenSimMusculoskeletalRunResponse;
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
  const [selectedMuscleKey, setSelectedMuscleKey] =
    useState<MusculoskeletalMuscleKey>("knee_extensor");
  const [selectedJointKey, setSelectedJointKey] = useState<MusculoskeletalJointKey>("knee");
  const [compareChoice, setCompareChoice] = useState("");
  const [intervalStart, setIntervalStart] = useState(0);
  const [intervalEnd, setIntervalEnd] = useState(view.duration_s);

  const frame = Math.min(
    view.rows - 1,
    Math.max(0, Math.round(Number.isFinite(time) ? time / view.sample_period_s : 0)),
  );
  const selectedMuscle =
    MUSCULOSKELETAL_MUSCLES.find((muscle) => muscle.key === selectedMuscleKey) ??
    MUSCULOSKELETAL_MUSCLES[0];
  const selectedJoint =
    MUSCULOSKELETAL_JOINTS.find((joint) => joint.key === selectedJointKey) ??
    MUSCULOSKELETAL_JOINTS[0];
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
      ? runMusculoskeletalOptions(client, workspaceId, compareId)
      : {
          queryKey: ["api", "workspace", "none", "runs", "none", "musculoskeletal"] as const,
          queryFn: (): Promise<OpenSimMusculoskeletalRunResponse> =>
            Promise.reject(new Error("no comparison run")),
          enabled: false,
        }),
    enabled: workspaceId !== null && compareId !== null,
  });
  const compareView = compareQuery.data;

  const muscleState = muscleStateAt(view, selectedMuscle.key, frame);
  const jointState = jointStateAt(view, selectedJoint, frame);
  const selectedMuscleModel = view.model.muscles.find((muscle) => muscle.name === selectedMuscle.key);

  const forceSeries = useMemo<PlotSeries[]>(
    () =>
      MUSCULOSKELETAL_MUSCLES.map((muscle, index) => {
        const channel = channelOfMusculoskeletal(view, muscle.forceQuantityId);
        return {
          key: muscle.forceQuantityId,
          label: `${muscle.short} (estimated)`,
          values: channel === undefined ? undefined : Float64Array.from(channel.values),
          color: PIGMENTS[index % PIGMENTS.length] ?? "var(--dy-ink)",
          width: muscle.key === selectedMuscleKey ? 2.4 : 1.2,
        };
      }),
    [view, selectedMuscleKey],
  );
  const activationSeries = useMemo<PlotSeries[]>(
    () =>
      MUSCULOSKELETAL_MUSCLES.map((muscle, index) => {
        const channel = channelOfMusculoskeletal(view, muscle.activationQuantityId);
        return {
          key: muscle.activationQuantityId,
          label: `${muscle.short} (estimated activation)`,
          values: channel === undefined ? undefined : Float64Array.from(channel.values),
          color: PIGMENTS[index % PIGMENTS.length] ?? "var(--dy-ink)",
          width: muscle.key === selectedMuscleKey ? 2.4 : 1.2,
        };
      }),
    [view, selectedMuscleKey],
  );
  const reactionSeries = useMemo<PlotSeries[]>(() => {
    const fxFy: PlotSeries[] = [
      {
        key: `${selectedJoint.key}-fx`,
        label: `${selectedJoint.short} reaction Fx (modeled)`,
        values: Float64Array.from(channelOfMusculoskeletal(view, selectedJoint.reactionFxQuantityId)?.values ?? []),
        color: PIGMENTS[0] ?? "var(--dy-ink)",
      },
      {
        key: `${selectedJoint.key}-fy`,
        label: `${selectedJoint.short} reaction Fy (modeled)`,
        values: Float64Array.from(channelOfMusculoskeletal(view, selectedJoint.reactionFyQuantityId)?.values ?? []),
        color: PIGMENTS[1] ?? "var(--dy-ink)",
      },
    ];
    if (compareView !== undefined && alignedForMusculoskeletalComparison(view, compareView)) {
      fxFy.push({
        key: `${selectedJoint.key}-fy-compare`,
        label: `${selectedJoint.short} reaction Fy (compare)`,
        values: Float64Array.from(
          channelOfMusculoskeletal(compareView, selectedJoint.reactionFyQuantityId)?.values ?? [],
        ),
        color: PIGMENTS[2] ?? "var(--dy-ink)",
        dashed: true,
      });
    }
    return fxFy;
  }, [view, compareView, selectedJoint]);
  const momentSeries = useMemo<PlotSeries[]>(() => {
    const series: PlotSeries[] = MUSCULOSKELETAL_JOINTS.map((joint, index) => ({
      key: joint.netMomentQuantityId,
      label: `${joint.short} net generalized moment (reference)`,
      values: Float64Array.from(channelOfMusculoskeletal(view, joint.netMomentQuantityId)?.values ?? []),
      color: PIGMENTS[index % PIGMENTS.length] ?? "var(--dy-ink)",
      dashed: true,
    }));
    series.push({
      key: "reserve-hip",
      label: "Hip reserve generalized force (ideal actuator)",
      values: Float64Array.from(channelOfMusculoskeletal(view, MUSCULOSKELETAL_JOINTS[0].reserveQuantityId)?.values ?? []),
      color: PIGMENTS[3] ?? "var(--dy-ink)",
      dashed: true,
    });
    series.push({
      key: "reserve-ankle",
      label: "Ankle reserve generalized force (ideal actuator)",
      values: Float64Array.from(channelOfMusculoskeletal(view, MUSCULOSKELETAL_JOINTS[2].reserveQuantityId)?.values ?? []),
      color: PIGMENTS[4] ?? "var(--dy-ink)",
      dashed: true,
    });
    return series;
  }, [view]);
  const balanceSeries = useMemo<PlotSeries[]>(
    () =>
      ["hip_flexion", "knee_flexion", "ankle_dorsiflexion"].map((coordinate, index) => ({
        key: `balance-${coordinate}`,
        label: `${coordinate.replace("_", " ")} moment balance residual`,
        values: Float64Array.from(
          seriesOfMusculoskeletal(view, `joint.${coordinate}.moment_balance_residual`) ?? [],
        ),
        color: PIGMENTS[index % PIGMENTS.length] ?? "var(--dy-ink)",
      })),
    [view],
  );
  const kktSeries = useMemo<PlotSeries[]>(
    () => [
      {
        key: "kkt",
        label: "Recruitment KKT residual",
        values: Float64Array.from(seriesOfMusculoskeletal(view, "diagnostics.kkt_residual") ?? []),
        color: PIGMENTS[2] ?? "var(--dy-ink)",
      },
      {
        key: "jr-force",
        label: "Joint reaction force residual (N)",
        values: Float64Array.from(
          seriesOfMusculoskeletal(view, "diagnostics.joint_reaction_force_residual") ?? [],
        ),
        color: PIGMENTS[1] ?? "var(--dy-ink)",
        dashed: true,
      },
    ],
    [view],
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
  const line = (a: Projected | null, b: Projected | null, className: string, key: string, extra?: Record<string, unknown>) =>
    a === null || b === null ? null : (
      <line key={key} className={className} x1={a.sx} y1={a.sy} x2={b.sx} y2={b.sy} {...extra} />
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

  const forceX = seriesOfMusculoskeletal(view, "external_force.x")?.[frame] ?? 0;
  const forceY = seriesOfMusculoskeletal(view, "external_force.y")?.[frame] ?? 0;
  const forceZ = seriesOfMusculoskeletal(view, "external_force.z")?.[frame] ?? 0;
  const copX = seriesOfMusculoskeletal(view, "external_cop.x")?.[frame] ?? 0;
  const copY = seriesOfMusculoskeletal(view, "external_cop.y")?.[frame] ?? 0;
  const copZ = seriesOfMusculoskeletal(view, "external_cop.z")?.[frame] ?? 0;
  const copPoint = toSvg([copX, copY, copZ]);
  const forceTip = toSvg([copX + forceX * 0.0006, copY + forceY * 0.0006, copZ + forceZ * 0.0006]);
  const peakForce = Math.max(1, view.summary.peak_muscle_force_n);

  const jointPoint = (key: MusculoskeletalJointKey) =>
    key === "hip" ? hip : key === "knee" ? knee : ankle;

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

  const intervalForce = useMemo(() => {
    const channel = channelOfMusculoskeletal(view, selectedMuscle.forceQuantityId);
    return channel === undefined
      ? null
      : intervalStats(tValues, channel.values, intervalStart, intervalEnd);
  }, [view, selectedMuscle, tValues, intervalStart, intervalEnd]);
  const intervalReaction = useMemo(() => {
    const channel = channelOfMusculoskeletal(view, selectedJoint.reactionFyQuantityId);
    return channel === undefined
      ? null
      : intervalStats(tValues, channel.values, intervalStart, intervalEnd);
  }, [view, selectedJoint, tValues, intervalStart, intervalEnd]);

  const compareAligned =
    compareView !== undefined && alignedForMusculoskeletalComparison(view, compareView);
  const compareRows = useMemo(
    () =>
      MUSCULOSKELETAL_MUSCLES.map((muscle) => {
        const left = channelOfMusculoskeletal(view, muscle.forceQuantityId)?.values;
        const right =
          compareView === undefined
            ? undefined
            : channelOfMusculoskeletal(compareView, muscle.forceQuantityId)?.values;
        return {
          muscle,
          maximumDifference: compareAligned ? maxAbsDifference(left, right) : null,
        };
      }),
    [view, compareView, compareAligned],
  );
  const compareJointRows = useMemo(
    () =>
      MUSCULOSKELETAL_JOINTS.map((joint) => ({
        joint,
        fxDifference: compareAligned
          ? maxAbsDifference(
              channelOfMusculoskeletal(view, joint.reactionFxQuantityId)?.values,
              compareView === undefined
                ? undefined
                : channelOfMusculoskeletal(compareView, joint.reactionFxQuantityId)?.values,
            )
          : null,
        fyDifference: compareAligned
          ? maxAbsDifference(
              channelOfMusculoskeletal(view, joint.reactionFyQuantityId)?.values,
              compareView === undefined
                ? undefined
                : channelOfMusculoskeletal(compareView, joint.reactionFyQuantityId)?.values,
            )
          : null,
      })),
    [view, compareView, compareAligned],
  );
  const comparePlotSeries = useMemo<PlotSeries[]>(() => {
    const left = channelOfMusculoskeletal(view, selectedMuscle.forceQuantityId);
    const right =
      compareView === undefined
        ? undefined
        : channelOfMusculoskeletal(compareView, selectedMuscle.forceQuantityId);
    const series: PlotSeries[] = [
      {
        key: "current",
        label: "Selected run (estimated force)",
        values: left === undefined ? undefined : Float64Array.from(left.values),
        color: PIGMENTS[0] ?? "var(--dy-ink)",
      },
    ];
    if (right !== undefined && compareAligned) {
      series.push({
        key: "compare",
        label: `Compare ${compareView?.run_id ?? "run"} (estimated force)`,
        values: Float64Array.from(right.values),
        color: PIGMENTS[1] ?? "var(--dy-ink)",
        dashed: true,
      });
    }
    return series;
  }, [view, compareView, compareAligned, selectedMuscle]);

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
      `# OpenSim musculoskeletal verified run report — ${view.run_id}`,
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
      "## Claim ceiling and distinctions",
      `- ${view.model.claims.execution_claim}`,
      `- ${view.model.claims.claim_limit}`,
      `- ${view.model.claims.estimated_vs_measured}`,
      "",
      "## Configuration",
      ...Object.entries(view.configuration).map(([key, value]) => `- ${key} = ${value}`),
      "",
      "## Native CSV convention",
      "- CSV export carries the complete native synchronized table in OpenSim signs; native knee_flexion angle and joint.knee_flexion.* columns are flexion-negative, while the canonical knee channels displayed in this view negate the knee angle and knee net moment.",
      "",
      "## Methods (distinct, versioned)",
      `- muscle_force_estimation: ${view.methods.muscle_force_estimation.method_id}@${view.methods.muscle_force_estimation.method_version}`,
      `- muscle_activation_analysis: ${view.methods.muscle_activation_analysis.method_id}@${view.methods.muscle_activation_analysis.method_version}`,
      `- joint_reaction_analysis: ${view.methods.joint_reaction_analysis.method_id}@${view.methods.joint_reaction_analysis.method_version}`,
      "",
      "## Recruitment assumptions, reserves and identifiability",
      `- activation exponent = ${view.recruitment.activation_exponent}`,
      `- reserve optimal force = ${view.recruitment.reserve_optimal_force_nm} N*m (ideal joint-space actuators, not muscles)`,
      `- objective: ${view.recruitment.objective}`,
      `- constraints: ${view.recruitment.constraints}`,
      `- optimizer: ${view.recruitment.optimizer}; convergence criterion ${view.recruitment.convergence_criterion}; max iterations ${view.recruitment.max_iterations}`,
      `- muscle control bounds [${view.recruitment.muscle_min_control}, ${view.recruitment.muscle_max_control}]; reserve control bounds [${view.recruitment.reserve_min_control}, ${view.recruitment.reserve_max_control}]`,
      `- muscles ${view.recruitment.muscle_count}; joint moment constraints ${view.recruitment.joint_moment_constraints}; moment-arm rank ${view.recruitment.moment_arm_rank}; null-space dimension ${view.recruitment.nullspace_dimension}`,
      `- identifiability: ${view.recruitment.identifiability}`,
      "",
      "## Numerical verification summary",
      `- moment balance residual max = ${view.summary.moment_balance_residual_max_nm.toExponential(3)} N*m`,
      `- recruitment KKT residual max = ${view.summary.kkt_optimality_residual_max.toExponential(3)}`,
      `- muscle force consistency residual max = ${view.summary.muscle_force_consistency_residual_max_n.toExponential(3)} N`,
      `- muscle geometry residual max = ${view.summary.muscle_geometry_residual_max_m.toExponential(3)} m`,
      `- net moment oracle residual max = ${view.summary.net_moment_oracle_residual_max_nm.toExponential(3)} N*m`,
      `- joint reaction force residual max = ${view.summary.joint_reaction_force_residual_max_n.toExponential(3)} N`,
      `- joint reaction moment residual max = ${view.summary.joint_reaction_moment_residual_max_nm.toExponential(3)} N*m`,
      `- control bound violation max = ${view.summary.control_bound_violation_max.toExponential(3)}`,
      `- reserve fraction max = ${formatNumber(view.summary.reserve_fraction_max, 4)}`,
      `- moment-arm condition number range = ${formatNumber(view.summary.moment_arm_condition_number_min, 3)}..${formatNumber(view.summary.moment_arm_condition_number_max, 3)}`,
      `- peak estimated muscle force = ${formatNumber(view.summary.peak_muscle_force_n, 3)} N; peak activation = ${formatNumber(view.summary.peak_activation, 4)}`,
      `- peak modeled hip/knee/ankle reaction force = ${formatNumber(view.summary.peak_hip_reaction_force_n, 2)} / ${formatNumber(view.summary.peak_knee_reaction_force_n, 2)} / ${formatNumber(view.summary.peak_ankle_reaction_force_n, 2)} N`,
      "",
      "## Selected muscle (estimated/modeled outputs, not measured)",
      `- ${selectedMuscle.label} (${selectedMuscle.key}) at frame ${frame + 1}/${view.rows}, t=${formatNumber(time, 2)} s`,
      `- estimated activation = ${formatNumber(muscleState.activation, 4)}; estimated force = ${formatNumber(muscleState.forceN, 3)} N`,
      `- muscle-tendon length = ${formatNumber(muscleState.lengthM, 4)} m; normalized fiber length = ${formatNumber(muscleState.normalizedFiberLength, 4)}; fiber velocity = ${formatNumber(muscleState.fiberVelocityMps, 4)} m/s`,
      `- pennation = ${formatNumber(muscleState.pennationAngleRad, 4)} rad; fiber force = ${formatNumber(muscleState.fiberForceN, 3)} N; active = ${formatNumber(muscleState.activeFiberForceN, 3)} N; passive = ${formatNumber(muscleState.passiveFiberForceN, 3)} N`,
      `- moment arms (hip/knee/ankle) = ${formatNumber(muscleState.momentArms.hip_flexion, 4)} / ${formatNumber(muscleState.momentArms.knee_flexion, 4)} / ${formatNumber(muscleState.momentArms.ankle_dorsiflexion, 4)} m`,
      "",
      "## Selected joint (modeled reaction, separate net moment reference)",
      `- ${selectedJoint.label} (${selectedJoint.jointName}) at frame ${frame + 1}/${view.rows}, t=${formatNumber(time, 2)} s`,
      `- canonical angle = ${formatNumber(jointState.angleRad, 4)} rad; net generalized moment (reference, not muscle force) = ${formatNumber(jointState.netMomentNm, 4)} N*m`,
      `- modeled joint reaction force fx/fy = ${formatNumber(jointState.reactionFxN, 3)} / ${formatNumber(jointState.reactionFyN, 3)} N; modeled pin-axis reaction moment mz = ${formatNumber(jointState.reactionMomentNm, 4)} N*m`,
      `- independent Newton-Euler oracle fx/fy/mz = ${formatNumber(jointState.reactionOracleFxN, 3)} / ${formatNumber(jointState.reactionOracleFyN, 3)} / ${formatNumber(jointState.reactionOracleMomentNm, 4)}`,
      `- reserve generalized force = ${formatNumber(jointState.reserveGeneralizedForceNm, 4)} N*m; reserve control = ${formatNumber(jointState.reserveControl, 4)}`,
      "",
      "## Interval",
      `- [${intervalStart}, ${intervalEnd}] s`,
      intervalForce === null
        ? `- ${selectedMuscle.label} estimated force: no samples in interval or invalid interval`
        : `- ${selectedMuscle.label} estimated force: samples ${intervalForce.samples}; min ${formatNumber(intervalForce.min, 3)} N; max ${formatNumber(intervalForce.max, 3)} N; mean ${formatNumber(intervalForce.mean, 3)} N; impulse ${formatNumber(intervalForce.impulse, 4)} N*s`,
      intervalReaction === null
        ? `- ${selectedJoint.label} modeled reaction fy: no samples in interval or invalid interval`
        : `- ${selectedJoint.label} modeled reaction fy: samples ${intervalReaction.samples}; min ${formatNumber(intervalReaction.min, 3)} N; max ${formatNumber(intervalReaction.max, 3)} N; mean ${formatNumber(intervalReaction.mean, 3)} N`,
    ];
    if (compareView !== undefined) {
      lines.push("", `## Comparison with ${compareView.run_id}`);
      if (!compareAligned) {
        lines.push(
          "- comparison refused: the runs are not on one common 100 Hz sample grid; no interpolation is performed",
        );
      } else {
        lines.push(
          `- compare configuration: activation exponent ${compareView.recruitment.activation_exponent}, reserve optimal force ${compareView.recruitment.reserve_optimal_force_nm} N*m`,
        );
        for (const { muscle, maximumDifference } of compareRows) {
          lines.push(
            `- ${muscle.label} estimated force max |difference| = ${maximumDifference === null ? "—" : maximumDifference.toExponential(3)} N`,
          );
        }
        for (const row of compareJointRows) {
          lines.push(
            `- ${row.joint.label} modeled reaction max |difference| fx/fy = ${row.fxDifference === null ? "—" : row.fxDifference.toExponential(3)} / ${row.fyDifference === null ? "—" : row.fyDifference.toExponential(3)} N`,
          );
        }
        lines.push(
          "- differences are between two estimated/modeled solutions, not against measured force or joint load",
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
    time,
    selectedMuscle,
    selectedJoint,
    muscleState,
    jointState,
    intervalStart,
    intervalEnd,
    intervalForce,
    intervalReaction,
    compareView,
    compareAligned,
    compareRows,
    compareJointRows,
  ]);

  const downloadReport = () =>
    downloadFile(`${view.run_id}-musculoskeletal-report.md`, report, "text/markdown;charset=utf-8");
  const downloadCsv = () =>
    downloadFile(`${view.run_id}-musculoskeletal.csv`, csv, "text/csv;charset=utf-8");

  return (
    <>
      <div className="lab-opensim-grid">
        <section className="lab-card lab-opensim-stage-card" aria-labelledby="ms-stage-title">
          <h2 id="ms-stage-title" className="lab-card-title lab-display">
            Muscle paths, estimated forces &amp; modeled joint reactions
          </h2>
          <p className="lab-marginal">
            {view.model.engine} {view.model.engine_version} · model{" "}
            {shortDigest(view.model.model_sha256, 12)}… · frame {frame + 1}/{view.rows} ·{" "}
            {formatNumber(time, 2)} s · activation exponent{" "}
            {formatNumber(view.recruitment.activation_exponent, 2)} · reserves{" "}
            {formatNumber(view.recruitment.reserve_optimal_force_nm, 1)} N·m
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
            aria-label="3D preview of the OpenSim muscle-actuated planar leg with estimated muscle paths, ground force and modeled joint reactions"
            onPointerDown={(event) => {
              event.currentTarget.setPointerCapture(event.pointerId);
            }}
            onPointerMove={drag}
          >
            <defs>
              <pattern id="ms-grid" width="40" height="40" patternUnits="userSpaceOnUse">
                <path
                  d="M 40 0 L 0 0 0 40"
                  fill="none"
                  stroke="var(--dy-rule, #d8d2c4)"
                  strokeWidth="0.5"
                />
              </pattern>
              <marker
                id="ms-force-arrow"
                viewBox="0 0 10 10"
                refX="8"
                refY="5"
                markerWidth="6"
                markerHeight="6"
                orient="auto-start-reverse"
              >
                <path d="M 0 0 L 10 5 L 0 10 z" fill="var(--dy-sanguine, #a43d33)" />
              </marker>
              <marker
                id="ms-reaction-arrow"
                viewBox="0 0 10 10"
                refX="8"
                refY="5"
                markerWidth="5"
                markerHeight="5"
                orient="auto-start-reverse"
              >
                <path d="M 0 0 L 10 5 L 0 10 z" fill="var(--dy-lapis, #2f5d8a)" />
              </marker>
            </defs>
            <rect x="0" y="0" width="500" height="480" fill="url(#ms-grid)" opacity="0.35" />
            <g className="lab-opensim-floor">
              {[-1, -0.5, 0, 0.5, 1].map((x) => (
                <g key={`ms-gx-${x}`}>
                  {line(
                    toSvg([x, 0, -0.6]),
                    toSvg([x, 0, 0.6]),
                    "lab-opensim-floor-line",
                    `ms-floor-x-${x}`,
                  )}
                </g>
              ))}
              {[-0.6, -0.3, 0, 0.3, 0.6].map((z) => (
                <g key={`ms-gz-${z}`}>
                  {line(
                    toSvg([-1, 0, z]),
                    toSvg([1, 0, z]),
                    "lab-opensim-floor-line",
                    `ms-floor-z-${z}`,
                  )}
                </g>
              ))}
            </g>
            <g className="lab-opensim-bones">
              {line(hip, knee, "lab-opensim-bone", "ms-thigh")}
              {line(knee, ankle, "lab-opensim-bone", "ms-shank")}
              {line(ankle, toe, "lab-opensim-bone", "ms-foot-toe")}
              {line(ankle, heel, "lab-opensim-bone", "ms-foot-heel")}
            </g>
            <g className="lab-ms-muscles">
              {MUSCULOSKELETAL_MUSCLES.map((muscle) => {
                const state = muscleStateAt(view, muscle.key, frame);
                const p1 = toSvg(state.pathP1);
                const p2 = toSvg(state.pathP2);
                if (p1 === null || p2 === null) {
                  return null;
                }
                const force = state.forceN ?? 0;
                const width = 1.2 + 4.8 * Math.min(1, Math.abs(force) / peakForce);
                const selected = muscle.key === selectedMuscleKey;
                return (
                  <g key={muscle.key}>
                    <line
                      className="lab-ms-muscle-line"
                      data-muscle={muscle.key}
                      data-selected={selected}
                      data-force-n={force}
                      data-activation={state.activation ?? ""}
                      x1={p1.sx}
                      y1={p1.sy}
                      x2={p2.sx}
                      y2={p2.sy}
                      stroke={selected ? "var(--dy-gold, #b08938)" : muscleColor(state.activation)}
                      strokeWidth={selected ? width + 1.4 : width}
                      strokeLinecap="round"
                      opacity={selected ? 0.95 : 0.6}
                      onClick={() => {
                        setSelectedMuscleKey(muscle.key);
                      }}
                    />
                    <circle
                      cx={p1.sx}
                      cy={p1.sy}
                      r={selected ? 3.2 : 2.0}
                      fill={selected ? "var(--dy-gold, #b08938)" : muscleColor(state.activation)}
                    />
                    <circle
                      cx={p2.sx}
                      cy={p2.sy}
                      r={selected ? 3.2 : 2.0}
                      fill={selected ? "var(--dy-gold, #b08938)" : muscleColor(state.activation)}
                    />
                  </g>
                );
              })}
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
                    r={1.8}
                  />
                );
              })}
            </g>
            <g className="lab-ms-reaction-layer">
              {MUSCULOSKELETAL_JOINTS.map((joint) => {
                const state = jointStateAt(view, joint, frame);
                const point = jointPoint(joint.key);
                const origin = skeleton.bodies.find((body) => body.name === joint.jointName.replace("_joint", ""))?.point;
                if (point === null || origin === undefined || origin === null) {
                  return null;
                }
                const fx = state.reactionFxN ?? 0;
                const fy = state.reactionFyN ?? 0;
                const tip = toSvg([origin[0] + fx * 0.00035, origin[1] + fy * 0.00035, origin[2]]);
                if (tip === null) {
                  return null;
                }
                return (
                  <g key={joint.key}>
                    <line
                      className="lab-ms-reaction-arrow"
                      data-joint={joint.jointName}
                      x1={point.sx}
                      y1={point.sy}
                      x2={tip.sx}
                      y2={tip.sy}
                      markerEnd="url(#ms-reaction-arrow)"
                      stroke={joint.key === selectedJointKey ? "var(--dy-lapis, #2f5d8a)" : "#8aa1b8"}
                      strokeWidth={joint.key === selectedJointKey ? 2.4 : 1.3}
                    />
                  </g>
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
                    markerEnd="url(#ms-force-arrow)"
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
              {MUSCULOSKELETAL_JOINTS.map((joint) => {
                const state = jointStateAt(view, joint, frame);
                const point = jointPoint(joint.key);
                if (point === null || state.reactionFyN === null) return null;
                return (
                  <text
                    key={joint.key}
                    x={point.sx + 7}
                    y={point.sy - 7}
                    className="lab-id-joint-label"
                    data-selected={joint.key === selectedJointKey}
                    data-joint={joint.jointName}
                  >
                    {joint.short} R {formatNumber(Math.hypot(state.reactionFxN ?? 0, state.reactionFyN), 1)} N
                  </text>
                );
              })}
            </g>
            <text x="16" y="26" className="lab-opensim-legend">
              muscle lines: width ~ estimated force | colour ~ estimated activation (not measured) · selected gold
            </text>
            <text x="16" y="44" className="lab-opensim-legend">
              arrow: applied ground force at CoP · blue arrows: modeled joint reactions (ground frame, not measured)
            </text>
            <text x="16" y="62" className="lab-opensim-legend">
              selected {selectedMuscle.label}: activation {formatNumber(muscleState.activation, 3)} · estimated force{" "}
              {formatNumber(muscleState.forceN, 1)} N · reserves {formatNumber(view.recruitment.reserve_optimal_force_nm, 1)} N·m
            </text>
          </svg>
          <div className="lab-opensim-playback" role="group" aria-label="Musculoskeletal playback">
            <button type="button" className="lab-action" onClick={togglePlay}>
              {playing ? "Pause" : "Play"}
            </button>
            <button type="button" className="lab-action" onClick={() => stepFrame(-1)}>
              Step −
            </button>
            <button
              type="button"
              className="lab-action"
              onClick={() => stepFrame(1)}
            >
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
              aria-label="Musculoskeletal sample time"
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
          <div className="lab-id-joint-select" role="group" aria-label="Muscle inspector selection">
            {MUSCULOSKELETAL_MUSCLES.map((muscle) => (
              <button
                key={muscle.key}
                type="button"
                className="lab-link-button"
                aria-pressed={selectedMuscleKey === muscle.key}
                onClick={() => setSelectedMuscleKey(muscle.key)}
              >
                {muscle.short}
              </button>
            ))}
          </div>
          <table
            className="lab-table lab-compact-table"
            aria-label={`Muscle inspector at ${formatNumber(time, 2)} s`}
          >
            <caption>
              Muscle inspector · {selectedMuscle.label} · frame {frame + 1}/{view.rows} ·{" "}
              {formatNumber(time, 2)} s (estimated/modeled outputs, not measured)
            </caption>
            <thead>
              <tr>
                <th scope="col">Quantity</th>
                <th scope="col" className="num">
                  Value
                </th>
                <th scope="col">Unit / meaning</th>
              </tr>
            </thead>
            <tbody>
              <tr>
                <th scope="row">Model parameters</th>
                <td className="num">{formatNumber(selectedMuscleModel?.max_isometric_force_n, 1)} N</td>
                <td>
                  Fmax · lopt {formatNumber(selectedMuscleModel?.optimal_fiber_length_m, 3)} m · slack{" "}
                  {formatNumber(selectedMuscleModel?.tendon_slack_length_m, 3)} m · {selectedMuscleModel?.model_type}
                </td>
              </tr>
              <tr>
                <th scope="row">Estimated activation</th>
                <td className="num">{formatNumber(muscleState.activation, 4)}</td>
                <td>static-optimization control, not EMG</td>
              </tr>
              <tr>
                <th scope="row">Estimated muscle force</th>
                <td className="num">{formatNumber(muscleState.forceN, 3)}</td>
                <td>N (not measured force; not net joint moment)</td>
              </tr>
              <tr>
                <th scope="row">Muscle-tendon length</th>
                <td className="num">{formatNumber(muscleState.lengthM, 4)}</td>
                <td>m (OpenSim MuscleAnalysis)</td>
              </tr>
              <tr>
                <th scope="row">Normalized fiber length</th>
                <td className="num">{formatNumber(muscleState.normalizedFiberLength, 4)}</td>
                <td>fiber equilibrium at estimated activation</td>
              </tr>
              <tr>
                <th scope="row">Fiber velocity</th>
                <td className="num">{formatNumber(muscleState.fiberVelocityMps, 4)}</td>
                <td>m/s</td>
              </tr>
              <tr>
                <th scope="row">Pennation angle</th>
                <td className="num">{formatNumber(muscleState.pennationAngleRad, 4)}</td>
                <td>rad</td>
              </tr>
              <tr>
                <th scope="row">Fiber force / active / passive</th>
                <td className="num">{formatNumber(muscleState.fiberForceN, 3)} N</td>
                <td>
                  active {formatNumber(muscleState.activeFiberForceN, 3)} N · passive{" "}
                  {formatNumber(muscleState.passiveFiberForceN, 3)} N (equilibrium compliant tendon)
                </td>
              </tr>
              <tr>
                <th scope="row">Moment arms (hip / knee / ankle)</th>
                <td className="num">
                  {formatNumber(muscleState.momentArms.hip_flexion, 4)} /{" "}
                  {formatNumber(muscleState.momentArms.knee_flexion, 4)} /{" "}
                  {formatNumber(muscleState.momentArms.ankle_dorsiflexion, 4)}
                </td>
                <td>m (signed; MuscleAnalysis against independent geometry oracle)</td>
              </tr>
              <tr>
                <th scope="row">Path p1 / p2 (ground)</th>
                <td className="num">
                  {formatNumber(muscleState.pathP1?.[0], 3)}, {formatNumber(muscleState.pathP1?.[1], 3)}
                </td>
                <td>
                  p1 ({selectedMuscleModel?.path_points[0]?.body}) → p2 (
                  {selectedMuscleModel?.path_points[1]?.body}) ·{" "}
                  {formatNumber(muscleState.pathP2?.[0], 3)}, {formatNumber(muscleState.pathP2?.[1], 3)} m
                </td>
              </tr>
            </tbody>
          </table>
          <div className="lab-id-joint-select" role="group" aria-label="Joint inspector selection">
            {MUSCULOSKELETAL_JOINTS.map((joint) => (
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
              Joint inspector · {selectedJoint.label} ({selectedJoint.jointName}) · frame {frame + 1}/
              {view.rows} · {formatNumber(time, 2)} s (modeled reaction, separate net moment reference)
            </caption>
            <thead>
              <tr>
                <th scope="col">Quantity</th>
                <th scope="col" className="num">
                  Value
                </th>
                <th scope="col">Unit / meaning</th>
              </tr>
            </thead>
            <tbody>
              <tr>
                <th scope="row">Canonical coordinate angle</th>
                <td className="num">{formatNumber(jointState.angleRad, 4)}</td>
                <td>rad (canonical flexion positive; knee negated from OpenSim native)</td>
              </tr>
              <tr>
                <th scope="row">Net generalized moment (reference)</th>
                <td className="num">{formatNumber(jointState.netMomentNm, 4)}</td>
                <td>N·m (OpenSim inverse dynamics; not a muscle force)</td>
              </tr>
              <tr>
                <th scope="row">Modeled joint reaction force fx / fy</th>
                <td className="num">
                  {formatNumber(jointState.reactionFxN, 3)} / {formatNumber(jointState.reactionFyN, 3)}
                </td>
                <td>N (OpenSim JointReaction on child in ground; not measured contact force)</td>
              </tr>
              <tr>
                <th scope="row">Modeled pin-axis reaction moment mz</th>
                <td className="num">{formatNumber(jointState.reactionMomentNm, 4)}</td>
                <td>N·m (includes ideal reserve generalized force)</td>
              </tr>
              <tr>
                <th scope="row">Independent Newton-Euler oracle fx / fy / mz</th>
                <td className="num">
                  {formatNumber(jointState.reactionOracleFxN, 3)} / {formatNumber(jointState.reactionOracleFyN, 3)} /{" "}
                  {formatNumber(jointState.reactionOracleMomentNm, 4)}
                </td>
                <td>N, N·m (numerical verification, not empirical validation)</td>
              </tr>
              <tr>
                <th scope="row">Reserve actuator generalized force / control</th>
                <td className="num">{formatNumber(jointState.reserveGeneralizedForceNm, 4)}</td>
                <td>
                  N·m / control {formatNumber(jointState.reserveControl, 4)} (ideal joint-space actuator, not muscle)
                </td>
              </tr>
            </tbody>
          </table>
          <p className="lab-marginal">
            Canonical signs: hip and ankle identity; knee angle and net moment negated from OpenSim.
            Estimated muscle forces and activations are one recruitment-dependent static-optimization
            solution, not measured forces/EMG and not net joint moments; modeled joint reactions are
            not directly measured joint contact loads.
          </p>
        </section>

        <section className="lab-card lab-opensim-plots" aria-labelledby="ms-plots-title">
          <h2 id="ms-plots-title" className="lab-card-title lab-display">
            Synchronized estimated muscle forces, activations and modeled reactions
          </h2>
          <p className="lab-marginal">
            Every channel is a verified canonical or native column of this sealed run; click a plot
            to seek all panes. Estimated muscle forces/activations and modeled joint reactions are
            distinct from measured forces and from net generalized joint moments.
          </p>
          <div className="lab-opensim-plot-grid">
            <Plot
              title="Estimated muscle forces"
              unit="N"
              t={t}
              series={forceSeries}
              spans={ZERO_SPANS}
              duration={view.duration_s}
              digits={1}
              note="8 estimated muscle-tendon tensions from static optimization (not measured, not net moments)"
            />
            <Plot
              title="Estimated muscle activation"
              unit="1"
              t={t}
              series={activationSeries}
              spans={ZERO_SPANS}
              duration={view.duration_s}
              digits={2}
              note="static-optimization activation controls in [0.01, 1] (not EMG)"
            />
            <Plot
              title={`Modeled ${selectedJoint.label} reaction`}
              unit="N"
              t={t}
              series={reactionSeries}
              spans={ZERO_SPANS}
              duration={view.duration_s}
              digits={1}
              note="OpenSim JointReaction child-in-ground components (modeled, not measured)"
            />
            <Plot
              title="Net moments (reference) and ideal reserve generalized forces"
              unit="N·m"
              t={t}
              series={momentSeries}
              spans={ZERO_SPANS}
              duration={view.duration_s}
              digits={2}
              note="net generalized moments are not muscle forces; reserves are ideal joint-space actuators"
            />
            <Plot
              title="Estimated-force moment balance residual"
              unit="N·m"
              t={t}
              series={balanceSeries}
              spans={ZERO_SPANS}
              duration={view.duration_s}
              digits={4}
              note="estimated muscle + reserve generalized moments minus OpenSim net moment per joint"
            />
            <Plot
              title="Recruitment and joint-reaction residuals"
              unit="1 / N"
              t={t}
              series={kktSeries}
              spans={ZERO_SPANS}
              duration={view.duration_s}
              digits={4}
              note="bounded least-norm KKT residual (dimensionless) and Newton-Euler force residual (N)"
            />
          </div>
          <h3 className="lab-card-title lab-display">Verified model, methods &amp; claim ceiling</h3>
          <table className="lab-table lab-compact-table" aria-label="Musculoskeletal methods">
            <thead>
              <tr>
                <th scope="col">Method</th>
                <th scope="col">Identifier</th>
                <th scope="col">Version</th>
                <th scope="col">Interpretation</th>
              </tr>
            </thead>
            <tbody>
              <tr>
                <th scope="row">Muscle-force estimation</th>
                <td>
                  <code>{view.methods.muscle_force_estimation.method_id}</code>
                </td>
                <td>{view.methods.muscle_force_estimation.method_version}</td>
                <td>estimated muscle forces, not measured forces or net joint moments</td>
              </tr>
              <tr>
                <th scope="row">Muscle activation analysis</th>
                <td>
                  <code>{view.methods.muscle_activation_analysis.method_id}</code>
                </td>
                <td>{view.methods.muscle_activation_analysis.method_version}</td>
                <td>estimated activation plus muscle analysis at estimated activation</td>
              </tr>
              <tr>
                <th scope="row">Joint-reaction analysis</th>
                <td>
                  <code>{view.methods.joint_reaction_analysis.method_id}</code>
                </td>
                <td>{view.methods.joint_reaction_analysis.method_version}</td>
                <td>modeled joint reaction wrench, not directly measured joint contact force</td>
              </tr>
            </tbody>
          </table>
          <p className="lab-marginal">
            Recruitment: {view.recruitment.objective} Bounds: muscles [
            {view.recruitment.muscle_min_control}, {view.recruitment.muscle_max_control}], reserves [
            {view.recruitment.reserve_min_control}, {view.recruitment.reserve_max_control}]; reserve
            optimal force {view.recruitment.reserve_optimal_force_nm} N·m. Identifiability:{" "}
            {view.recruitment.identifiability}
          </p>
          <dl className="lab-id-metrics">
            <div>
              <dt>Moment balance residual max</dt>
              <dd>{view.summary.moment_balance_residual_max_nm.toExponential(3)} N·m</dd>
            </div>
            <div>
              <dt>Recruitment KKT residual max</dt>
              <dd>{view.summary.kkt_optimality_residual_max.toExponential(3)}</dd>
            </div>
            <div>
              <dt>Muscle force consistency residual max</dt>
              <dd>{view.summary.muscle_force_consistency_residual_max_n.toExponential(3)} N</dd>
            </div>
            <div>
              <dt>Muscle geometry residual max</dt>
              <dd>{view.summary.muscle_geometry_residual_max_m.toExponential(3)} m</dd>
            </div>
            <div>
              <dt>Joint reaction force residual max</dt>
              <dd>{view.summary.joint_reaction_force_residual_max_n.toExponential(3)} N</dd>
            </div>
            <div>
              <dt>Joint reaction moment residual max</dt>
              <dd>{view.summary.joint_reaction_moment_residual_max_nm.toExponential(3)} N·m</dd>
            </div>
            <div>
              <dt>Reserve fraction max</dt>
              <dd>{formatNumber(view.summary.reserve_fraction_max, 4)}</dd>
            </div>
            <div>
              <dt>Peak estimated muscle force</dt>
              <dd>{formatNumber(view.summary.peak_muscle_force_n, 2)} N</dd>
            </div>
            <div>
              <dt>Peak activation</dt>
              <dd>{formatNumber(view.summary.peak_activation, 4)}</dd>
            </div>
            <div>
              <dt>Peak modeled hip/knee/ankle reaction force</dt>
              <dd>
                {formatNumber(view.summary.peak_hip_reaction_force_n, 1)} /{" "}
                {formatNumber(view.summary.peak_knee_reaction_force_n, 1)} /{" "}
                {formatNumber(view.summary.peak_ankle_reaction_force_n, 1)} N
              </dd>
            </div>
          </dl>
          <p className="lab-marginal">{view.model.claims.execution_claim}</p>
          <p className="lab-marginal">{view.model.claims.claim_limit}</p>
          <p className="lab-marginal">{view.model.claims.estimated_vs_measured}</p>
          <ul className="lab-id-limitations">
            {view.limitations.map((limitation) => (
              <li key={limitation}>{limitation}</li>
            ))}
          </ul>
        </section>
      </div>

      <section className="lab-card lab-opensim-extra" aria-labelledby="ms-interval-title">
        <h2 id="ms-interval-title" className="lab-card-title lab-display">
          Interval &amp; export
        </h2>
        <div className="lab-opensim-interval">
          <label className="lab-field">
            <span>Start time (s)</span>
            <input
              type="number"
              aria-label="Interval start seconds"
              step={view.sample_period_s}
              min={0}
              max={view.duration_s}
              value={intervalStart}
              onChange={(event) => setIntervalStart(Number(event.target.value))}
            />
          </label>
          <label className="lab-field">
            <span>End time (s)</span>
            <input
              type="number"
              aria-label="Interval end seconds"
              step={view.sample_period_s}
              min={0}
              max={view.duration_s}
              value={intervalEnd}
              onChange={(event) => setIntervalEnd(Number(event.target.value))}
            />
          </label>
        </div>
        {!Number.isFinite(intervalStart) || !Number.isFinite(intervalEnd) || intervalStart > intervalEnd ? (
          <p className="lab-refusal" role="alert">
            Interval refused: the start time must not exceed the end time.
          </p>
        ) : (
          <table className="lab-table lab-compact-table" aria-label="Interval statistics">
            <caption>
              Interval [{formatNumber(intervalStart, 3)}, {formatNumber(intervalEnd, 3)}] s
            </caption>
            <thead>
              <tr>
                <th scope="col">Signal</th>
                <th scope="col" className="num">Samples</th>
                <th scope="col" className="num">Min</th>
                <th scope="col" className="num">Max</th>
                <th scope="col" className="num">Mean</th>
                <th scope="col" className="num">Impulse</th>
              </tr>
            </thead>
            <tbody>
              <tr>
                <th scope="row">{selectedMuscle.label} estimated force (N)</th>
                <td className="num">{intervalForce?.samples ?? "—"}</td>
                <td className="num">{formatNumber(intervalForce?.min, 3)}</td>
                <td className="num">{formatNumber(intervalForce?.max, 3)}</td>
                <td className="num">{formatNumber(intervalForce?.mean, 3)}</td>
                <td className="num">{formatNumber(intervalForce?.impulse, 4)}</td>
              </tr>
              <tr>
                <th scope="row">{selectedJoint.label} modeled reaction fy (N)</th>
                <td className="num">{intervalReaction?.samples ?? "—"}</td>
                <td className="num">{formatNumber(intervalReaction?.min, 3)}</td>
                <td className="num">{formatNumber(intervalReaction?.max, 3)}</td>
                <td className="num">{formatNumber(intervalReaction?.mean, 3)}</td>
                <td className="num">{formatNumber(intervalReaction?.impulse, 4)}</td>
              </tr>
            </tbody>
          </table>
        )}
        <div className="lab-opensim-actions">
          <button type="button" className="lab-action" onClick={downloadReport}>
            Download verified report (Markdown)
          </button>
          <button type="button" className="lab-action" onClick={downloadCsv}>
            Download synchronized view (CSV)
          </button>
          <button type="button" className="lab-action" onClick={() => onEvidence(view.run_id)}>
            Evidence folio
          </button>
        </div>
        <p className="lab-marginal">
          Exports are derived views of this verified run, not sealed evidence bundles and not
          measured force data. CSV includes the complete native synchronized table with estimated
          muscle forces/activations, modeled joint reactions, reserves and residuals, in native
          OpenSim signs (knee_flexion native angle and net moment are flexion-negative; canonical
          knee angle/net-moment channels in this view negate them).
        </p>
      </section>

      <section className="lab-card lab-opensim-extra" aria-labelledby="ms-compare-title">
        <h2 id="ms-compare-title" className="lab-card-title lab-display">
          Compare with another verified run
        </h2>
        {otherRuns.length === 0 ? (
          <p className="lab-note">
            Run a second verified musculoskeletal configuration (for example a recruitment exponent
            or reserve-capacity preset) to compare two estimated/modeled solutions.
          </p>
        ) : (
          <>
            <label className="lab-field">
              <span>Compare verified musculoskeletal run</span>
              <select
                aria-label="Compare verified musculoskeletal run"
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
            {compareQuery.isError ? (
              <p className="lab-refusal" role="alert">
                The comparison run could not be read: {describeError(compareQuery.error)}
              </p>
            ) : null}
            {compareView !== undefined && !compareAligned ? (
              <p className="lab-refusal" role="alert">
                Comparison refused: the runs are not on one common 100 Hz sample grid; no
                interpolation is performed.
              </p>
            ) : null}
            {compareView !== undefined && compareAligned ? (
              <>
                <p className="lab-marginal">
                  Comparison run {compareView.run_id}: activation exponent{" "}
                  {compareView.recruitment.activation_exponent}, reserve optimal force{" "}
                  {compareView.recruitment.reserve_optimal_force_nm} N·m. Differences are between two
                  estimated/modeled solutions; they are not differences from measured force.
                </p>
                <Plot
                  title={`${selectedMuscle.label} estimated force: selected vs comparison`}
                  unit="N"
                  t={t}
                  series={comparePlotSeries}
                  spans={ZERO_SPANS}
                  duration={view.duration_s}
                  digits={2}
                  note="dashed comparison overlay on the common sample grid; no interpolation"
                />
                <table className="lab-table lab-compact-table" aria-label="Muscle force comparison">
                  <caption>Maximum absolute estimated muscle force difference (B − A)</caption>
                  <thead>
                    <tr>
                      <th scope="col">Muscle</th>
                      <th scope="col" className="num">Max |difference| (N)</th>
                    </tr>
                  </thead>
                  <tbody>
                    {compareRows.map(({ muscle, maximumDifference }) => (
                      <tr key={muscle.key}>
                        <th scope="row">{muscle.label}</th>
                        <td className="num">
                          {maximumDifference === null ? "—" : maximumDifference.toExponential(3)}
                        </td>
                      </tr>
                    ))}
                  </tbody>
                </table>
                <table className="lab-table lab-compact-table" aria-label="Joint reaction comparison">
                  <caption>Maximum absolute modeled joint reaction force difference (B − A)</caption>
                  <thead>
                    <tr>
                      <th scope="col">Joint</th>
                      <th scope="col" className="num">Fx (N)</th>
                      <th scope="col" className="num">Fy (N)</th>
                    </tr>
                  </thead>
                  <tbody>
                    {compareJointRows.map((row) => (
                      <tr key={row.joint.key}>
                        <th scope="row">{row.joint.label}</th>
                        <td className="num">
                          {row.fxDifference === null ? "—" : row.fxDifference.toExponential(3)}
                        </td>
                        <td className="num">
                          {row.fyDifference === null ? "—" : row.fyDifference.toExponential(3)}
                        </td>
                      </tr>
                    ))}
                  </tbody>
                </table>
              </>
            ) : null}
          </>
        )}
      </section>

      <section className="lab-card lab-opensim-extra" aria-labelledby="ms-evidence-title">
        <h2 id="ms-evidence-title" className="lab-card-title lab-display">
          Verification, metrics &amp; adapter checks
        </h2>
        {evidenceError !== undefined ? (
          <p className="lab-refusal" role="alert">
            The run evidence could not be read: {describeError(evidenceError)}
          </p>
        ) : evidence === undefined ? (
          <p className="lab-marginal">reading the verified evidence record…</p>
        ) : (
          <>
            <CheckTable
              title="Numerical verification checks"
              rows={toCheckRows(evidence.verification)}
            />
            <CheckTable title="Benchmark metrics" rows={toMetricRows(evidence.metrics)} />
            <CheckTable title="Producer adapter checks" rows={toAdapterRows(evidence.adapter_checks)} />
            <p className="lab-marginal">
              Sealed run: execution digest {view.execution_evidence_digest ?? "—"}; derived digest{" "}
              {view.derived_evidence_digest ?? "—"}; trajectory sha256 {view.trajectory_sha256}.
            </p>
          </>
        )}
      </section>
    </>
  );
}

type CheckRow = {
  readonly id: string;
  readonly label: string;
  readonly status: string;
  readonly value: string;
  readonly bound: string;
};

function CheckTable({ title, rows }: { title: string; rows: readonly CheckRow[] }) {
  return (
    <table className="lab-table lab-compact-table" aria-label={title}>
      <caption>{title}</caption>
      <thead>
        <tr>
          <th scope="col">Check</th>
          <th scope="col">Status</th>
          <th scope="col" className="num">Value</th>
          <th scope="col">Bound / tolerance</th>
        </tr>
      </thead>
      <tbody>
        {rows.map((row) => (
          <tr key={row.id} data-status={row.status}>
            <th scope="row">
              <code>{row.id}</code>
              <small>{row.label}</small>
            </th>
            <td>{row.status}</td>
            <td className="num">{row.value}</td>
            <td>{row.bound}</td>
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
    status: check.status,
    value: check.value === null ? "—" : formatNumber(check.value, 6),
    bound: `${check.tolerance ?? "—"} ${check.unit}`,
  }));
}

function toMetricRows(metrics: readonly RunEvidenceResponse["metrics"][number][]): CheckRow[] {
  return metrics.map((metric) => ({
    id: metric.metric_id,
    label: metric.label,
    status: metric.status,
    value: metric.value === null ? "—" : formatNumber(metric.value, 6),
    bound: metric.threshold === null ? "reported" : `${metric.threshold} ${metric.unit}`,
  }));
}

function toAdapterRows(checks: readonly AdapterCheckView[]): CheckRow[] {
  return checks.map((check) => ({
    id: check.criterion_id,
    label: check.label,
    status: check.status,
    value: check.value === null ? "—" : formatNumber(check.value, 6),
    bound: `${check.bound} ${check.unit}`,
  }));
}
