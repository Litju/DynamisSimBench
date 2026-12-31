/** A compact verified OpenSim musculoskeletal read model fixture for frontend tests. */

import { RUN_EVIDENCE } from "./run-fixtures";

export const MUSCULOSKELETAL_RUN_ID = "run-ab12cd34ef-007";
export const MUSCULOSKELETAL_REALIZATION_ID = "rl.opensim.planar-leg-musculoskeletal";

const MARKERS = [
  "hip",
  "knee_prox",
  "thigh_mid",
  "knee_dist",
  "ankle",
  "shank_mid",
  "toe",
  "heel",
] as const;
const BODIES = ["thigh", "shank", "foot"] as const;
const JOINTS = ["hip_flexion", "knee_flexion", "ankle_dorsiflexion"] as const;
const MUSCLES = [
  "hip_flexor",
  "hip_extensor",
  "knee_extensor",
  "knee_flexor",
  "ankle_plantarflexor",
  "ankle_dorsiflexor",
  "rectus_femoris",
  "gastrocnemius",
] as const;
const RESERVES = [
  { name: "reserve_hip_flexion", coordinate: "hip_flexion" },
  { name: "reserve_knee_flexion", coordinate: "knee_flexion" },
  { name: "reserve_ankle_dorsiflexion", coordinate: "ankle_dorsiflexion" },
] as const;
const JOINT_DEFS = [
  { key: "hip", joint: "thigh_joint", coordinate: "hip_flexion", reserve: "reserve_hip_flexion" },
  { key: "knee", joint: "shank_joint", coordinate: "knee_flexion", reserve: "reserve_knee_flexion" },
  { key: "ankle", joint: "foot_joint", coordinate: "ankle_dorsiflexion", reserve: "reserve_ankle_dorsiflexion" },
] as const;

function series(name: string, values: readonly number[]): { name: string; values: number[] } {
  return { name, values: [...values] };
}

export function musculoskeletalViewRaw(
  rows = 3,
  runId = MUSCULOSKELETAL_RUN_ID,
  exponent = 2,
): Record<string, unknown> {
  const t = Array.from({ length: rows }, (_, index) => index * 0.01);
  const frameSeries = (base: number, step: number) =>
    Array.from({ length: rows }, (_, index) => base + index * step);
  const hipAngle = frameSeries(0.349, 0.05);
  const kneeAngleNative = frameSeries(-0.698, -0.04);
  const ankleAngle = frameSeries(0.0837, 0.01);
  const hipMoment = frameSeries(6.5, -0.4);
  const kneeNativeMoment = frameSeries(-2.9, -0.2);
  const kneeMoment = kneeNativeMoment.map((value) => -value);
  const ankleMoment = frameSeries(-7.6, -0.1);
  const forceX = frameSeries(18, -2);
  const forceY = frameSeries(130, 2);
  const momentZ = frameSeries(1.5, -0.2);
  const muscleForce: Record<string, number[]> = {};
  const muscleActivation: Record<string, number[]> = {};
  const muscleLength: Record<string, number[]> = {};
  const muscleFiberLength: Record<string, number[]> = {};
  const muscleNormalizedFiber: Record<string, number[]> = {};
  const muscleFiberVelocity: Record<string, number[]> = {};
  const musclePennation: Record<string, number[]> = {};
  const muscleFiberForce: Record<string, number[]> = {};
  const muscleActiveForce: Record<string, number[]> = {};
  const musclePassiveForce: Record<string, number[]> = {};
  const muscleMomentArms: Record<string, Record<string, number[]>> = {};
  for (const [index, name] of MUSCLES.entries()) {
    muscleForce[name] = frameSeries(80 + index * 15, 5 + index);
    muscleActivation[name] = Array.from(
      { length: rows },
      (_, row) => 0.2 + index * 0.03 + row * 0.01,
    );
    muscleLength[name] = frameSeries(0.21 + index * 0.01, 0.001);
    muscleFiberLength[name] = frameSeries(0.08 + index * 0.002, 0.0005);
    muscleNormalizedFiber[name] = frameSeries(0.95, 0.02);
    muscleFiberVelocity[name] = frameSeries(-0.02, 0.01);
    musclePennation[name] = frameSeries(0, 0);
    muscleFiberForce[name] = muscleForce[name] ?? [];
    muscleActiveForce[name] = (muscleForce[name] ?? []).map((value) => value * 0.9);
    musclePassiveForce[name] = (muscleForce[name] ?? []).map((value) => value * 0.1);
    muscleMomentArms[name] = {};
    for (const [jointIndex, coordinate] of JOINTS.entries()) {
      muscleMomentArms[name][coordinate] = frameSeries(
        (jointIndex === 0 && index <= 1) || (jointIndex === 1 && index >= 2 && index <= 3) || (jointIndex === 2 && index >= 4 && index <= 5)
          ? 0.04
          : 0.0,
        0.0002,
      );
    }
  }
  const reserveControl: Record<string, number[]> = {};
  const reserveForce: Record<string, number[]> = {};
  for (const [index, reserve] of RESERVES.entries()) {
    reserveControl[reserve.name] = frameSeries(0.05 + index * 0.02, 0.01);
    reserveForce[reserve.name] = (reserveControl[reserve.name] ?? []).map((value) => value * 20);
  }
  const jointReactions: Record<string, { fx: number[]; fy: number[]; mz: number[] }> = {};
  for (const [index, joint] of JOINT_DEFS.entries()) {
    jointReactions[joint.joint] = {
      fx: frameSeries(-30 - index * 5, -2),
      fy: frameSeries(-200 - index * 20, -3),
      mz: frameSeries(0.5 + index * 0.1, 0.05),
    };
  }
  const diagnostics: Record<string, number[]> = {
    "diagnostics.moment_balance_residual": frameSeries(2e-4, 1e-5),
    "diagnostics.kkt_residual": frameSeries(5e-4, 1e-5),
    "diagnostics.muscle_force_consistency_residual": frameSeries(1e-6, 1e-7),
    "diagnostics.muscle_geometry_residual": frameSeries(1e-9, 0),
    "diagnostics.joint_reaction_force_residual": frameSeries(3e-4, 1e-5),
    "diagnostics.joint_reaction_moment_residual": frameSeries(2e-4, 1e-5),
    "diagnostics.control_bound_violation": frameSeries(0, 0),
    "diagnostics.moment_arm_rank": frameSeries(3, 0),
    "diagnostics.moment_arm_condition_number": frameSeries(2.05, 0.01),
    "diagnostics.reserve_fraction_max": frameSeries(0.1, 0.02),
  };

  const channel = (
    quantityId: string,
    label: string,
    unit: string,
    frameId: string,
    signConvention: string,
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
    transform: "identity@1.0.0",
    source,
    values: [...values],
  });

  const channels = [
    channel("q.opensim.ms-hip-flexion", "Hip flexion angle", "1", "joint-hinge", "flexion positive", "coordinate.hip_flexion.angle", hipAngle),
    channel("q.opensim.ms-knee-flexion", "Knee flexion angle", "1", "joint-hinge", "flexion positive", "coordinate.knee_flexion.angle", kneeAngleNative.map((value) => -value)),
    channel("q.opensim.ms-ankle-dorsiflexion", "Ankle dorsiflexion angle", "1", "joint-hinge", "dorsiflexion positive", "coordinate.ankle_dorsiflexion.angle", ankleAngle),
    channel("q.opensim.ms-hip-net-moment", "Hip net generalized moment", "N*m", "joint-hinge", "flexion moment positive", "joint.hip_flexion.net_moment", hipMoment),
    channel("q.opensim.ms-knee-net-moment", "Knee net generalized moment", "N*m", "joint-hinge", "flexion moment positive", "joint.knee_flexion.net_moment", kneeMoment),
    channel("q.opensim.ms-ankle-net-moment", "Ankle net generalized moment", "N*m", "joint-hinge", "dorsiflexion moment positive", "joint.ankle_dorsiflexion.net_moment", ankleMoment),
    ...MUSCLES.map((name) =>
      channel(
        `q.opensim.ms-muscle-${name.replace(/_/g, "-")}-force`,
        `Estimated ${name.replace(/_/g, " ")} muscle force`,
        "N",
        "muscle-path",
        "estimated model force, not measured and not a net joint moment",
        `muscle.${name}.force`,
        muscleForce[name] ?? [],
      ),
    ),
    ...MUSCLES.map((name) =>
      channel(
        `q.opensim.ms-muscle-${name.replace(/_/g, "-")}-activation`,
        `Estimated ${name.replace(/_/g, " ")} muscle activation`,
        "1",
        "scalar",
        "estimated activation in [0.01, 1], not EMG",
        `muscle.${name}.activation`,
        muscleActivation[name] ?? [],
      ),
    ),
    ...JOINT_DEFS.flatMap((joint) => [
      channel(
        `q.opensim.ms-${joint.key}-joint-reaction-fx`,
        `${joint.key} joint reaction force x`,
        "N",
        "opensim-ground",
        "modeled reaction, not measured contact force",
        `joint.${joint.joint}.reaction.fx`,
        jointReactions[joint.joint]?.fx ?? [],
      ),
      channel(
        `q.opensim.ms-${joint.key}-joint-reaction-fy`,
        `${joint.key} joint reaction force y`,
        "N",
        "opensim-ground",
        "modeled reaction, not measured contact force",
        `joint.${joint.joint}.reaction.fy`,
        jointReactions[joint.joint]?.fy ?? [],
      ),
      channel(
        `q.opensim.ms-${joint.key}-joint-reaction-moment-z`,
        `${joint.key} joint reaction moment z`,
        "N*m",
        "opensim-ground",
        "modeled pin-axis reaction moment including ideal reserve torque",
        `joint.${joint.joint}.reaction.mz`,
        jointReactions[joint.joint]?.mz ?? [],
      ),
    ]),
    ...JOINT_DEFS.map((joint) =>
      channel(
        `q.opensim.ms-${joint.key}-reserve-generalized-force`,
        `${joint.key} reserve actuator generalized force`,
        "N*m",
        "joint-hinge",
        "ideal joint-space reserve actuator, not a muscle force",
        `reserve.${joint.reserve}.generalized_force`,
        reserveForce[joint.reserve] ?? [],
      ),
    ),
    channel("q.opensim.ms-moment-balance-residual-max", "Moment balance residual maximum", "N*m", "scalar", "non-negative", "diagnostics.moment_balance_residual", diagnostics["diagnostics.moment_balance_residual"] ?? []),
    channel("q.opensim.ms-kkt-optimality-residual-max", "Recruitment KKT optimality residual maximum", "1", "scalar", "non-negative", "diagnostics.kkt_residual", diagnostics["diagnostics.kkt_residual"] ?? []),
    channel("q.opensim.ms-muscle-force-consistency-residual-max", "Muscle force consistency residual maximum", "N", "scalar", "non-negative", "diagnostics.muscle_force_consistency_residual", diagnostics["diagnostics.muscle_force_consistency_residual"] ?? []),
    channel("q.opensim.ms-muscle-geometry-residual-max", "Muscle geometry residual maximum", "m", "scalar", "non-negative", "diagnostics.muscle_geometry_residual", diagnostics["diagnostics.muscle_geometry_residual"] ?? []),
    channel("q.opensim.ms-joint-reaction-force-residual-max", "Joint reaction force residual maximum", "N", "scalar", "non-negative", "diagnostics.joint_reaction_force_residual", diagnostics["diagnostics.joint_reaction_force_residual"] ?? []),
    channel("q.opensim.ms-joint-reaction-moment-residual-max", "Joint reaction moment residual maximum", "N*m", "scalar", "non-negative", "diagnostics.joint_reaction_moment_residual", diagnostics["diagnostics.joint_reaction_moment_residual"] ?? []),
    channel("q.opensim.ms-reserve-fraction-max", "Reserve fraction maximum", "1", "scalar", "non-negative", "diagnostics.reserve_fraction_max", diagnostics["diagnostics.reserve_fraction_max"] ?? []),
  ];

  const seriesList: { name: string; values: number[] }[] = [series("t", t)];
  for (const [jointIndex, name] of JOINTS.entries()) {
    const angles = jointIndex === 0 ? hipAngle : jointIndex === 1 ? kneeAngleNative : ankleAngle;
    seriesList.push(
      series(`coordinate.${name}.angle`, angles),
      series(`coordinate.${name}.speed`, frameSeries(0.5, -0.05)),
      series(`coordinate.${name}.acceleration`, frameSeries(0.01, -0.1)),
      series(`joint.${name}.net_moment`, jointIndex === 1 ? kneeNativeMoment : jointIndex === 0 ? hipMoment : ankleMoment),
      series(`joint.${name}.analytic_net_moment`, jointIndex === 1 ? kneeNativeMoment : jointIndex === 0 ? hipMoment : ankleMoment),
      series(`joint.${name}.moment_balance_residual`, frameSeries(2e-4, 1e-5)),
    );
  }
  seriesList.push(
    series("kinetic.total", frameSeries(1.2, 0.2)),
    series("external_force.x", forceX),
    series("external_force.y", forceY),
    series("external_force.z", frameSeries(0, 0)),
    series("external_cop.x", frameSeries(0.045, 0.002)),
    series("external_cop.y", frameSeries(0, 0)),
    series("external_cop.z", frameSeries(0, 0)),
    series("external_moment.x", frameSeries(0, 0)),
    series("external_moment.y", frameSeries(0, 0)),
    series("external_moment.z", momentZ),
  );
  for (const [bodyIndex, body] of BODIES.entries()) {
    const origins =
      bodyIndex === 0
        ? [0, 0.9, 0]
        : bodyIndex === 1
          ? [0.136, 0.524, 0]
          : [0, 0.148, 0];
    for (const [axisIndex, axis] of (["x", "y", "z"] as const).entries()) {
      seriesList.push(
        series(
          `body.${body}.origin.${axis}`,
          t.map((_, index) => (origins[axisIndex] ?? 0) + (axis === "x" ? index * 0.01 : 0)),
        ),
      );
    }
  }
  for (const marker of MARKERS) {
    const local: readonly [number, number, number] =
      marker === "toe" ? [0.1, -0.02, 0] : marker === "heel" ? [-0.03, 0.02, 0] : [0.02, 0.5, 0];
    for (const [axisIndex, axis] of (["x", "y", "z"] as const).entries()) {
      seriesList.push(
        series(
          `marker.${marker}.model.${axis}`,
          t.map((_, index) => (local[axisIndex] ?? 0) + (axis === "x" ? index * 0.01 : 0)),
        ),
      );
    }
  }
  for (const [muscleIndex, name] of MUSCLES.entries()) {
    const p1 = [0.02 + muscleIndex * 0.005, 0.78 + (muscleIndex % 3) * 0.1, 0];
    const p2 = [0.015 + muscleIndex * 0.005, 0.3 + (muscleIndex % 4) * 0.12, 0];
    seriesList.push(
      series(`muscle.${name}.activation`, muscleActivation[name] ?? []),
      series(`muscle.${name}.force`, muscleForce[name] ?? []),
      series(`muscle.${name}.force_oracle`, muscleForce[name] ?? []),
      series(`muscle.${name}.force_model_residual`, frameSeries(1e-6, 0)),
      series(`muscle.${name}.length`, muscleLength[name] ?? []),
      series(`muscle.${name}.length_oracle`, muscleLength[name] ?? []),
      series(`muscle.${name}.fiber_length`, muscleFiberLength[name] ?? []),
      series(`muscle.${name}.normalized_fiber_length`, muscleNormalizedFiber[name] ?? []),
      series(`muscle.${name}.fiber_velocity`, muscleFiberVelocity[name] ?? []),
      series(`muscle.${name}.pennation_angle`, musclePennation[name] ?? []),
      series(`muscle.${name}.fiber_force`, muscleFiberForce[name] ?? []),
      series(`muscle.${name}.active_fiber_force`, muscleActiveForce[name] ?? []),
      series(`muscle.${name}.passive_fiber_force`, musclePassiveForce[name] ?? []),
    );
    for (const coordinate of JOINTS) {
      seriesList.push(
        series(
          `muscle.${name}.moment_arm.${coordinate}`,
          muscleMomentArms[name]?.[coordinate] ?? [],
        ),
      );
    }
    for (const [pointIndex, point] of (["p1", "p2"] as const).entries()) {
      const base = pointIndex === 0 ? p1 : p2;
      for (const [axisIndex, axis] of (["x", "y", "z"] as const).entries()) {
        seriesList.push(
          series(
            `muscle.${name}.path.${point}.${axis}`,
            t.map((_, index) => (base[axisIndex] ?? 0) + (index === 1 && axis === "x" ? 0.01 : 0)),
          ),
        );
      }
    }
  }
  for (const reserve of RESERVES) {
    seriesList.push(
      series(`reserve.${reserve.name}.control`, reserveControl[reserve.name] ?? []),
      series(`reserve.${reserve.name}.generalized_force`, reserveForce[reserve.name] ?? []),
      series(
        `reserve.${reserve.name}.fraction`,
        (reserveControl[reserve.name] ?? []).map((value) => Math.abs(value)),
      ),
    );
  }
  for (const joint of JOINT_DEFS) {
    const reaction = jointReactions[joint.joint];
    seriesList.push(
      series(`joint.${joint.joint}.reaction.fx`, reaction?.fx ?? []),
      series(`joint.${joint.joint}.reaction.fy`, reaction?.fy ?? []),
      series(`joint.${joint.joint}.reaction.fz`, frameSeries(0, 0)),
      series(`joint.${joint.joint}.reaction.mx`, frameSeries(0, 0)),
      series(`joint.${joint.joint}.reaction.my`, frameSeries(0, 0)),
      series(`joint.${joint.joint}.reaction.mz`, reaction?.mz ?? []),
      series(`joint.${joint.joint}.reaction.px`, frameSeries(0, 0)),
      series(`joint.${joint.joint}.reaction.py`, frameSeries(0.5, 0)),
      series(`joint.${joint.joint}.reaction.pz`, frameSeries(0, 0)),
      series(`joint.${joint.joint}.reaction_oracle.fx`, reaction?.fx ?? []),
      series(`joint.${joint.joint}.reaction_oracle.fy`, reaction?.fy ?? []),
      series(`joint.${joint.joint}.reaction_oracle.mz`, reaction?.mz ?? []),
      series(`joint.${joint.joint}.reaction_residual.fx`, frameSeries(1e-4, 0)),
      series(`joint.${joint.joint}.reaction_residual.fy`, frameSeries(1e-4, 0)),
      series(`joint.${joint.joint}.reaction_residual.mz`, frameSeries(1e-4, 0)),
    );
  }
  for (const [name, values] of Object.entries(diagnostics)) {
    seriesList.push(series(name, values));
  }

  const muscles = MUSCLES.map((name, index) => ({
    name,
    model_type: "Thelen2003Muscle",
    path_points: [
      { name: "p1", body: index <= 1 || index === 6 ? "ground" : index === 7 ? "thigh" : index <= 3 ? "thigh" : "shank", location_m: [0.06, 1.02, 0], role: "origin" },
      { name: "p2", body: index >= 4 ? "foot" : index >= 2 ? "shank" : "thigh", location_m: [0.04, -0.12, 0], role: "insertion" },
    ],
    max_isometric_force_n: 1200 + index * 50,
    optimal_fiber_length_m: 0.1,
    tendon_slack_length_m: 0.15,
    pennation_angle_at_optimal_rad: 0,
    max_contraction_velocity_per_s: 10,
    min_control: 0.01,
    max_control: 1,
    crosses_coordinates: index === 6 ? ["hip_flexion", "knee_flexion"] : index === 7 ? ["knee_flexion", "ankle_dorsiflexion"] : [JOINTS[Math.min(2, Math.floor(index / 2))] ?? "hip_flexion"],
  }));
  const reserves = RESERVES.map((reserve) => ({
    name: reserve.name,
    model_type: "CoordinateActuator",
    coordinate: reserve.coordinate,
    declared_nominal_optimal_force_nm: 20,
    min_control: -1,
    max_control: 1,
    meaning: "ideal joint-space reserve actuator, not a muscle and not measured",
  }));
  const methods = {
    muscle_force_estimation: {
      method_id: "opensim.static-optimization.muscle-force",
      method_version: "1.0.0",
      engine_method: "OpenSim StaticOptimization analysis",
    },
    muscle_activation_analysis: {
      method_id: "opensim.muscle-analysis.activation",
      method_version: "1.0.0",
      engine_method: "OpenSim MuscleAnalysis analysis and Thelen2003Muscle equilibrium",
    },
    joint_reaction_analysis: {
      method_id: "opensim.joint-reaction.modeled",
      method_version: "1.0.0",
      engine_method: "OpenSim JointReaction analysis",
    },
  };
  const claims = {
    execution_claim:
      "Numerical qualification of OpenSim 4.6 muscle-force estimation, muscle activation analysis and modeled joint reaction analysis on a synthetic planar fixture. Estimated muscle forces are not measured forces or net joint moments.",
    claim_limit:
      "Synthetic planar fixture with authored muscles and reserve actuators; estimated/modeled outputs only, not measured forces or joint loads.",
    estimated_vs_measured:
      "all muscle forces and activations are model estimates from static optimization; none is a measured force, measured EMG or net joint moment",
    limitations: [
      "Synthetic planar fixture only; not human motion, not measured muscle force or joint load and not empirical validation.",
    ],
  };
  return {
    run_id: runId,
    status: "verified",
    rows,
    sample_period_s: 0.01,
    duration_s: 0.01 * Math.max(0, rows - 1),
    claim: claims.execution_claim,
    limitations: claims.limitations,
    execution_evidence_digest: "a".repeat(64),
    derived_evidence_digest: "b".repeat(64),
    trajectory_sha256: "c".repeat(64),
    configuration: {
      "f.opensim.ms-activation-exponent": exponent,
      "f.opensim.ms-reserve-optimal-force": 20,
    },
    model: {
      schema: "dynamisbench.opensim.musculoskeletal.model/1",
      model_sha256: "d".repeat(64),
      engine: "opensim",
      engine_version: "4.6.0",
      model_name: "planar_leg",
      units: { length: "m", mass: "kg", time: "s", force: "N", moment: "N*m" },
      frames: { opensim_ground: "x forward, y up, z right", joint_hinge: "z axis" },
      bodies: BODIES.map((name, index) => ({
        name,
        parent: index === 0 ? "ground" : (BODIES[index - 1] ?? "ground"),
        mass_kg: index === 0 ? 8 : index === 1 ? 4 : 1,
        com_m: index === 2 ? [0.05, -0.02, 0] : [0, -0.2, 0],
        inertia_kg_m2: [0.1, 0.02, 0.1],
        parent_offset_m: [0, index === 0 ? 0.9 : -0.4, 0],
      })),
      coordinates: JOINTS.map((name, index) => ({
        name,
        joint: index === 0 ? "thigh_joint" : index === 1 ? "shank_joint" : "foot_joint",
        unit: "1",
        range_rad: [-2.6, 2.1],
        native_default_rad: 0,
      })),
      markers: MARKERS.map((name, index) => ({
        name,
        body: BODIES[Math.min(2, Math.floor(index / 3))] ?? "foot",
        local_position_m: [0, 0, 0.05],
      })),
      muscles,
      reserves,
      methods,
      claims,
      metadata_sha256: "f".repeat(64),
      claim: claims.execution_claim,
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
      xml_file: "ms_external_loads.xml",
      data_file: "ms_external_loads.mot",
      name: "ground_force",
      applied_to_body: "foot",
      force_expressed_in_body: "ground",
      point_expressed_in_body: "ground",
      force_identifier: "ground_force_v",
      point_identifier: "ground_force_p",
      torque_identifier: "ground_torque_",
      applied_cop_offset_x_m: 0,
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
    methods,
    recruitment: {
      method: methods.muscle_force_estimation,
      activation_exponent: exponent,
      reserve_optimal_force_nm: 20,
      objective: "minimize sum of squared actuator control parameters",
      constraints: "generalized accelerations equal target motion accelerations; box bounds",
      optimizer: "SimTK InteriorPoint (IPOPT) through OpenSim StaticOptimization",
      convergence_criterion: 1e-9,
      max_iterations: 300,
      muscle_min_control: 0.01,
      muscle_max_control: 1,
      reserve_min_control: -1,
      reserve_max_control: 1,
      muscle_count: 8,
      joint_moment_constraints: 3,
      moment_arm_rank: 3,
      nullspace_dimension: 5,
      identifiability:
        "eight muscles cross three joint-moment constraints; muscle moment-arm rank 3 and null space 5; estimated forces are one recruitment-dependent solution, not unique physiological forces",
    },
    summary: {
      moment_balance_residual_max_nm: 2.1e-4,
      kkt_optimality_residual_max: 5.1e-4,
      muscle_force_consistency_residual_max_n: 1.1e-6,
      muscle_geometry_residual_max_m: 1e-9,
      net_moment_oracle_residual_max_nm: 1e-14,
      joint_reaction_force_residual_max_n: 3.1e-4,
      joint_reaction_moment_residual_max_nm: 2.1e-4,
      control_bound_violation_max: 0,
      reserve_fraction_max: 0.12,
      synchronization_time_error_max_s: 0,
      moment_arm_rank: 3,
      moment_arm_condition_number_min: 2.05,
      moment_arm_condition_number_max: 2.1,
      peak_muscle_force_n: 400,
      peak_activation: 0.6,
      peak_reserve_generalized_force_nm: 2.4,
      peak_hip_reaction_force_n: 290,
      peak_knee_reaction_force_n: 410,
      peak_ankle_reaction_force_n: 940,
      peak_hip_reaction_moment_nm: 2.2,
      peak_knee_reaction_moment_nm: 0.6,
      peak_ankle_reaction_moment_nm: 7.1,
      peak_kinetic_energy_j: 3.3,
    },
    channels,
    series: seriesList.filter((entry) => entry.name !== "t"),
  };
}

export function musculoskeletalEvidenceRaw(
  runId = MUSCULOSKELETAL_RUN_ID,
): Record<string, unknown> {
  const base = structuredClone(RUN_EVIDENCE) as Record<string, unknown>;
  return {
    ...base,
    run_id: runId,
    claim:
      "Numerical qualification of OpenSim 4.6 muscle-force estimation, muscle activation analysis and modeled joint reaction analysis on a synthetic planar fixture; estimated muscle forces are not measured forces or net joint moments.",
  };
}
