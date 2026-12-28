/** A compact verified OpenSim inverse-dynamics read model fixture for frontend tests. */

import { RUN_EVIDENCE } from "./run-fixtures";

export const INVERSE_DYNAMICS_RUN_ID = "run-ab12cd34ef-005";
export const INVERSE_DYNAMICS_REALIZATION_ID = "rl.opensim.planar-leg-inverse-dynamics";

const MARKERS = ["hip", "knee_prox", "thigh_mid", "knee_dist", "ankle", "shank_mid", "toe", "heel"] as const;
const BODIES = ["thigh", "shank", "foot"] as const;
const JOINTS = ["hip_flexion", "knee_flexion", "ankle_dorsiflexion"] as const;

function series(name: string, values: readonly number[]): { name: string; values: number[] } {
  return { name, values: [...values] };
}

export function inverseDynamicsViewRaw(
  rows = 3,
  runId = INVERSE_DYNAMICS_RUN_ID,
  offset = 0,
): Record<string, unknown> {
  const t = Array.from({ length: rows }, (_, index) => index * 0.01);
  const hipAngle = t.map((_, index) => 0.349 + index * 0.05);
  const kneeAngleNative = t.map((_, index) => -0.698 - index * 0.04);
  const kneeAngle = kneeAngleNative.map((value) => -value);
  const ankleAngle = t.map(() => 0.0837);
  const hipSpeed = t.map(() => 1.64);
  const kneeSpeed = t.map((_, index) => -0.3 - index * 0.02);
  const ankleSpeed = t.map(() => 0.48);
  const hipAcceleration = t.map(() => 0.01);
  const kneeAcceleration = t.map(() => -2.58);
  const ankleAcceleration = t.map(() => -0.82);
  const hipMoment = t.map((_, index) => 6.5 - index * 0.4);
  const kneeMoment = t.map((_, index) => 2.9 + index * 0.2);
  const ankleMoment = t.map((_, index) => -7.6 - index * 0.1);
  const hipNativeMoment = hipMoment;
  const kneeNativeMoment = kneeMoment.map((value) => -value);
  const ankleNativeMoment = ankleMoment;
  const hipPower = hipMoment.map((value, index) => value * (hipSpeed[index] ?? 0));
  const kneePower = kneeMoment.map((value, index) => value * (-(kneeSpeed[index] ?? 0)));
  const anklePower = ankleMoment.map((value, index) => value * (ankleSpeed[index] ?? 0));
  const forceX = t.map((_, index) => 18 - index * 2);
  const forceY = t.map((_, index) => 130 + index * 2);
  const forceZ = t.map(() => 0);
  const copX = t.map((_, index) => 0.045 + offset + index * 0.002);
  const copY = t.map(() => 0);
  const copZ = t.map(() => 0);
  const momentX = t.map(() => 0);
  const momentY = t.map(() => 0);
  const momentZ = t.map((_, index) => 1.5 - index * 0.2);
  const kinetic = t.map((_, index) => 1.2 + index * 0.2);
  const residual = t.map(() => 1e-14);
  const residualMax = t.map(() => 1e-14);

  const coordinateSeries = JOINTS.flatMap((name, jointIndex) => {
    const angles = jointIndex === 0 ? hipAngle : jointIndex === 1 ? kneeAngleNative : ankleAngle;
    const speeds = jointIndex === 0 ? hipSpeed : jointIndex === 1 ? kneeSpeed : ankleSpeed;
    const accelerations =
      jointIndex === 0 ? hipAcceleration : jointIndex === 1 ? kneeAcceleration : ankleAcceleration;
    const moments = jointIndex === 0 ? hipNativeMoment : jointIndex === 1 ? kneeNativeMoment : ankleNativeMoment;
    const powers = jointIndex === 0 ? hipPower : jointIndex === 1 ? kneePower : anklePower;
    return [
      series(`coordinate.${name}.angle`, angles),
      series(`coordinate.${name}.speed`, speeds),
      series(`coordinate.${name}.acceleration`, accelerations),
      series(`joint.${name}.moment`, moments),
      series(`joint.${name}.analytic_moment`, moments),
      series(`joint.${name}.moment_residual`, residual),
      series(`joint.${name}.power`, powers),
    ];
  });

  const bodySeries = BODIES.flatMap((body, bodyIndex) => {
    const origins =
      bodyIndex === 0
        ? [0, 0.9, 0]
        : bodyIndex === 1
          ? [0.136, 0.524, 0]
          : [0, 0.148, 0];
    return (["x", "y", "z"] as const).map((axis, axisIndex) =>
      series(
        `body.${body}.origin.${axis}`,
        t.map((_, index) => (origins[axisIndex] ?? 0) + (axis === "x" ? index * 0.01 : 0)),
      ),
    );
  });
  const markerSeries = MARKERS.flatMap((marker) => {
    const local: readonly [number, number, number] =
      marker === "toe" ? [0.1, -0.02, 0] : marker === "heel" ? [-0.03, 0.02, 0] : [0.02, 0.5, 0];
    return (["x", "y", "z"] as const).map((axis, axisIndex) =>
      series(
        `marker.${marker}.model.${axis}`,
        t.map((_, index) => (local[axisIndex] ?? 0) + (axis === "x" ? index * 0.01 : 0)),
      ),
    );
  });

  const channel = (
    quantityId: string,
    label: string,
    unit: string,
    frameId: string,
    signConvention: string,
    transform: string,
    source: string,
    values: readonly number[],
  ) => ({
    quantity_id: quantityId,
    quantity_version: "1.0.0",
    label,
    description: label,
    unit,
    frame_id: frameId,
    sign_convention: signConvention,
    transform,
    source,
    values: [...values],
  });

  return {
    run_id: runId,
    status: "verified",
    rows,
    sample_period_s: 0.01,
    duration_s: 0.01 * Math.max(0, rows - 1),
    claim:
      "Numerical qualification of OpenSim 4.6 measured-motion inverse dynamics on a synthetic planar fixture; net generalized joint moments only.",
    limitations: [
      "Synthetic planar fixture only; not human motion, not muscle forces and not empirical validation.",
    ],
    execution_evidence_digest: "a".repeat(64),
    derived_evidence_digest: "b".repeat(64),
    trajectory_sha256: "c".repeat(64),
    configuration: { "f.opensim.id-cop-offset-x": offset },
    model: {
      schema: "dynamisbench.opensim.inverse-dynamics.model/1",
      model_sha256: "d".repeat(64),
      engine: "opensim",
      engine_version: "4.6.0",
      model_name: "planar_leg",
      units: { length: "m", mass: "kg", time: "s", force: "N", moment: "N*m", energy: "J", power: "W" },
      frames: { opensim_ground: "x forward, y up, z right", joint_hinge: "z axis" },
      bodies: BODIES.map((name, index) => ({
        name,
        parent: index === 0 ? "ground" : (BODIES[index - 1] ?? "ground"),
        mass_kg: index === 0 ? 8 : index === 1 ? 4 : 1,
        com_m: index === 2 ? [0.05, -0.02, 0] : [0, -0.2, 0],
        inertia_kg_m2: index === 0 ? [0.1, 0.02, 0.1] : index === 1 ? [0.05, 0.01, 0.05] : [0.005, 0.002, 0.005],
        parent_offset_m: [0, index === 0 ? 0.9 : -0.4, 0],
      })),
      coordinates: JOINTS.map((name, index) => ({
        name,
        joint: index === 0 ? "thigh_joint" : index === 1 ? "shank_joint" : "foot_joint",
        unit: "1",
        range_rad: index === 1 ? [-2.6, 0.09] : [-0.7, 2.1],
        native_default_rad: 0,
      })),
      markers: MARKERS.map((name, index) => ({
        name,
        body: BODIES[Math.min(2, Math.floor(index / 3))] ?? "foot",
        local_position_m: [0, 0, 0.05],
      })),
      metadata_sha256: "f".repeat(64),
      claim: "Synthetic planar fixture; not human motion.",
    },
    kinematics: {
      format: "opensim-mot",
      sample_rate_hz: 100,
      rows,
      native_angle_unit: "rad",
      stored_angle_unit: "rad",
      angles_converted_to_radians: false,
      coordinates: [...JOINTS],
    },
    external_loads: {
      format: "opensim-externalloads-xml-and-mot-storage",
      xml_file: "id_external_loads.xml",
      data_file: "id_external_loads.mot",
      name: "ground_force",
      applied_to_body: "foot",
      force_expressed_in_body: "ground",
      point_expressed_in_body: "ground",
      force_identifier: "ground_force_v",
      point_identifier: "ground_force_p",
      torque_identifier: "ground_torque_",
      applied_cop_offset_x_m: offset,
      columns: [
        "ground_force_vx",
        "ground_force_vy",
        "ground_force_vz",
        "ground_force_px",
        "ground_force_py",
        "ground_force_pz",
        "ground_torque_x",
        "ground_torque_y",
        "ground_torque_z",
      ],
      units: { force: "N", point: "m", torque: "N*m", time: "s" },
    },
    differentiation: {
      method: "uniform-fourth-order-finite-difference",
      method_version: "1.0.0",
      filter_policy: "none",
      sample_period_s: 0.01,
    },
    calibration: {
      method: "identity-declared-si-input",
      method_version: "1.0.0",
      transform: "identity",
    },
    solver: {
      solver: "OpenSim InverseDynamicsSolver",
      precision: "float64",
      applied_loads: "model-gravity-and-one-ExternalForce",
      returned_quantity: "net-generalized-joint-moments-N*m",
      claim_boundary: "net generalized joint moments only; no muscle forces or joint contact loads",
    },
    summary: {
      moment_residual_max_nm: 1e-14,
      synchronization_time_error_max_s: 0,
      kinetic_energy_max_j: kinetic[kinetic.length - 1] ?? 0,
    },
    channels: [
      channel("q.opensim.hip-flexion", "Hip flexion", "1", "joint-hinge", "flexion positive", "identity@1.0.0", "coordinate.hip_flexion.angle", hipAngle),
      channel("q.opensim.knee-flexion", "Knee flexion", "1", "joint-hinge", "flexion positive", "negate@1.0.0", "coordinate.knee_flexion.angle", kneeAngle),
      channel("q.opensim.ankle-dorsiflexion", "Ankle dorsiflexion", "1", "joint-hinge", "dorsiflexion positive", "identity@1.0.0", "coordinate.ankle_dorsiflexion.angle", ankleAngle),
      channel("q.opensim.id-hip-flexion-moment", "Hip flexion net generalized moment", "kg*m^2/s^2", "joint-hinge", "flexion moment positive", "identity@1.0.0", "joint.hip_flexion.moment", hipMoment),
      channel("q.opensim.id-knee-flexion-moment", "Knee flexion net generalized moment", "kg*m^2/s^2", "joint-hinge", "flexion moment positive", "negate@1.0.0", "joint.knee_flexion.moment", kneeMoment),
      channel("q.opensim.id-ankle-dorsiflexion-moment", "Ankle dorsiflexion net generalized moment", "kg*m^2/s^2", "joint-hinge", "dorsiflexion moment positive", "identity@1.0.0", "joint.ankle_dorsiflexion.moment", ankleMoment),
      channel("q.opensim.id-hip-flexion-power", "Hip flexion net generalized power", "kg*m^2/s^3", "joint-hinge", "power into flexion positive", "identity@1.0.0", "joint.hip_flexion.power", hipPower),
      channel("q.opensim.id-knee-flexion-power", "Knee flexion net generalized power", "kg*m^2/s^3", "joint-hinge", "power into flexion positive", "identity@1.0.0", "joint.knee_flexion.power", kneePower),
      channel("q.opensim.id-ankle-dorsiflexion-power", "Ankle dorsiflexion net generalized power", "kg*m^2/s^3", "joint-hinge", "power into dorsiflexion positive", "identity@1.0.0", "joint.ankle_dorsiflexion.power", anklePower),
      channel("q.opensim.id-ground-reaction-force-x", "Ground reaction force x", "kg*m/s^2", "opensim-ground", "force applied to foot +x", "identity@1.0.0", "external_force.x", forceX),
      channel("q.opensim.id-ground-reaction-force-y", "Ground reaction force y", "kg*m/s^2", "opensim-ground", "force applied to foot +y", "identity@1.0.0", "external_force.y", forceY),
      channel("q.opensim.id-ground-reaction-force-z", "Ground reaction force z", "kg*m/s^2", "opensim-ground", "force applied to foot +z", "identity@1.0.0", "external_force.z", forceZ),
      channel("q.opensim.id-ground-reaction-torque-z", "Ground reaction free torque z", "kg*m^2/s^2", "opensim-ground", "right-handed +z", "identity@1.0.0", "external_moment.z", momentZ),
      channel("q.opensim.id-total-kinetic-energy", "Total kinetic energy", "kg*m^2/s^2", "scalar", "non-negative", "identity@1.0.0", "kinetic.total", kinetic),
      channel("q.opensim.id-moment-verification-residual-max", "Moment verification residual maximum", "kg*m^2/s^2", "scalar", "non-negative", "identity@1.0.0", "joint.moment_residual.max", residualMax),
    ],
    series: [
      ...coordinateSeries,
      series("joint.moment_residual.max", residualMax),
      series("external_force.x", forceX),
      series("external_force.y", forceY),
      series("external_force.z", forceZ),
      series("external_cop.x", copX),
      series("external_cop.y", copY),
      series("external_cop.z", copZ),
      series("external_moment.x", momentX),
      series("external_moment.y", momentY),
      series("external_moment.z", momentZ),
      series("kinetic.total", kinetic),
      ...bodySeries,
      ...markerSeries,
    ],
  };
}

export function inverseDynamicsEvidenceRaw(
  runId = INVERSE_DYNAMICS_RUN_ID,
): Record<string, unknown> {
  const base = structuredClone(RUN_EVIDENCE) as Record<string, unknown>;
  return {
    ...base,
    run_id: runId,
    claim:
      "Numerical qualification of OpenSim 4.6 measured-motion inverse dynamics on a synthetic planar fixture; net generalized joint moments only.",
  };
}
