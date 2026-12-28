/** A compact verified OpenSim scaling/IK read model fixture for frontend tests. */

import { RUN_EVIDENCE } from "./run-fixtures";

export const OPEN_SIM_RUN_ID = "run-bf0a2c6d93-004";
export const OPEN_SIM_REALIZATION_ID = "rl.opensim.planar-leg-scaling-ik";

const MARKERS = ["hip", "knee_prox", "thigh_mid", "knee_dist", "ankle", "shank_mid", "toe", "heel"] as const;
const BODIES = ["thigh", "shank", "foot"] as const;
const COORDS = ["hip_flexion", "knee_flexion", "ankle_dorsiflexion"] as const;

function series(name: string, values: readonly number[]): { name: string; values: number[] } {
  return { name, values: [...values] };
}

export function openSimViewRaw(rows = 3): Record<string, unknown> {
  const t = Array.from({ length: rows }, (_, index) => index * 0.01);
  const hip = t.map((_, index) => 0.3 + index * 0.1);
  const knee = t.map((_, index) => -0.7 - index * 0.05);
  const ankle = t.map(() => 0.1);
  const rms = t.map((_, index) => 0.001 + index * 0.0001);
  const max = t.map((_, index) => 0.002 + index * 0.0001);
  const errors = MARKERS.map((marker) => series(`marker.${marker}.error`, t.map(() => 0.001)));
  const bodySeries = BODIES.flatMap((body, bodyIndex) =>
    (["x", "y", "z"] as const).map((axis, axisIndex) =>
      series(`body.${body}.origin.${axis}`, t.map(() => (axisIndex === 0 ? 0 : axisIndex === 1 ? 0.9 - bodyIndex * 0.4 : 0))),
    ),
  );
  const modelMarkers = MARKERS.flatMap((marker) =>
    (["x", "y", "z"] as const).map((axis) =>
      series(`marker.${marker}.model.${axis}`, t.map((_, index) => (axis === "x" ? 0.05 * index : 0.5))),
    ),
  );
  const measuredMarkers = MARKERS.flatMap((marker) =>
    (["x", "y", "z"] as const).map((axis) =>
      series(`marker.${marker}.measured.${axis}`, t.map((_, index) => (axis === "x" ? 0.05 * index : 0.5))),
    ),
  );
  return {
    run_id: OPEN_SIM_RUN_ID,
    status: "verified",
    rows,
    sample_period_s: 0.01,
    duration_s: 0.02,
    claim: "Numerical qualification of OpenSim 4.6 scaling and inverse kinematics on a synthetic planar fixture.",
    limitations: ["Synthetic planar fixture only; not human motion and not empirical validation."],
    execution_evidence_digest: "a".repeat(64),
    derived_evidence_digest: "b".repeat(64),
    trajectory_sha256: "c".repeat(64),
    configuration: { "f.opensim.hip-marker-weight": 1, "f.opensim.ik-accuracy": 1e-5 },
    model: {
      schema: "dynamisbench.opensim.scaling-ik.model/1",
      model_sha256: "d".repeat(64),
      scaled_model_sha256: "e".repeat(64),
      engine: "opensim",
      engine_version: "4.6.0",
      model_name: "planar_leg",
      bodies: BODIES.map((name, index) => ({
        name,
        parent: index === 0 ? "ground" : BODIES[index - 1],
        mass_kg: index === 0 ? 8 : index === 1 ? 4 : 1,
        scale_factors: index === 0 ? [1.1, 1.1, 1.1] : index === 1 ? [1.06, 1.06, 1.06] : [0.95, 0.95, 0.95],
        parent_offset_m: [0, index === 0 ? 0.9 : -0.4, 0],
      })),
      coordinates: COORDS.map((name, index) => ({
        name,
        unit: "1",
        range_rad: index === 1 ? [-2.6, 0.09] : [-0.7, 2.1],
        native_default_rad: 0,
      })),
      markers: MARKERS.map((name, index) => ({
        name,
        body: BODIES[Math.min(2, Math.floor(index / 3))],
        local_position_m: [0, 0, 0.05],
        weight: 1,
      })),
      metadata_sha256: "f".repeat(64),
      claim: "Synthetic planar fixture; not human motion.",
    },
    scaling: {
      method: "measurement-pairs",
      scale_factors: {
        thigh: [1.1, 1.1, 1.1],
        shank: [1.06, 1.06, 1.06],
        foot: [0.95, 0.95, 0.95],
      },
      measurements: [
        { name: "thigh_length", markers: ["hip", "knee_prox"], body: "thigh", measured_distance_m: 0.4, scaled_model_distance_m: 0.4, error_m: 0 },
      ],
      max_pair_error_m: 0,
      max_scale_factor_error: 0,
    },
    ik: {
      solver: "InverseKinematicsTool",
      accuracy: 1e-5,
      marker_weights: Object.fromEntries(MARKERS.map((marker) => [marker, 1])),
      sampled_rows: rows,
      max_rms_marker_error_m: rms[rms.length - 1] ?? 0,
      max_max_marker_error_m: max[max.length - 1] ?? 0,
      native_mot_angle_unit: "deg",
      stored_angle_unit: "rad",
      angles_converted_to_radians: true,
    },
    channels: [
      {
        quantity_id: "q.opensim.hip-flexion",
        quantity_version: "1.0.0",
        label: "Hip flexion",
        description: "Sagittal hip flexion angle.",
        unit: "1",
        frame_id: "joint-hinge",
        sign_convention: "anatomical flexion positive",
        transform: "identity@1.0.0",
        source: "coordinate.hip_flexion.angle",
        values: hip,
      },
      {
        quantity_id: "q.opensim.knee-flexion",
        quantity_version: "1.0.0",
        label: "Knee flexion",
        description: "Sagittal knee flexion angle.",
        unit: "1",
        frame_id: "joint-hinge",
        sign_convention: "anatomical flexion positive",
        transform: "negate@1.0.0",
        source: "coordinate.knee_flexion.angle",
        values: knee.map((value) => -value),
      },
      {
        quantity_id: "q.opensim.ankle-dorsiflexion",
        quantity_version: "1.0.0",
        label: "Ankle dorsiflexion",
        description: "Sagittal ankle dorsiflexion angle.",
        unit: "1",
        frame_id: "joint-hinge",
        sign_convention: "anatomical dorsiflexion positive",
        transform: "identity@1.0.0",
        source: "coordinate.ankle_dorsiflexion.angle",
        values: ankle,
      },
      {
        quantity_id: "q.opensim.ik-marker-error-rms",
        quantity_version: "1.0.0",
        label: "IK marker residual RMS",
        description: "Per-frame RMS marker residual.",
        unit: "m",
        frame_id: "world",
        sign_convention: "non-negative distance",
        transform: "identity@1.0.0",
        source: "marker.error.rms",
        values: rms,
      },
      {
        quantity_id: "q.opensim.ik-marker-error-max",
        quantity_version: "1.0.0",
        label: "IK marker residual maximum",
        description: "Per-frame maximum marker residual.",
        unit: "m",
        frame_id: "world",
        sign_convention: "non-negative distance",
        transform: "identity@1.0.0",
        source: "marker.error.max",
        values: max,
      },
    ],
    series: [
      series("marker.error.rms", rms),
      series("marker.error.max", max),
      ...errors,
      ...bodySeries,
      ...modelMarkers,
      ...measuredMarkers,
    ],
  };
}

export function openSimEvidenceRaw(): Record<string, unknown> {
  const base = structuredClone(RUN_EVIDENCE) as Record<string, unknown>;
  return {
    ...base,
    run_id: OPEN_SIM_RUN_ID,
    claim: "Numerical qualification of OpenSim 4.6 scaling and inverse kinematics on a synthetic planar fixture.",
  };
}
