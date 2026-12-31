/**
 * Pure helpers for the OpenSim musculoskeletal read model.
 *
 * The musculoskeletal folio and Study & Runs share these projections so a run is routed by
 * its admitted realization identity and estimated muscle force/activation and modeled joint
 * reaction channels stay in one place. Every value is a read of the verified view only.
 */

import type {
  OpenSimChannel,
  OpenSimMusculoskeletalRunResponse,
} from "../api/run-types";

export const OPEN_SIM_MUSCULOSKELETAL_REALIZATION_ID = "rl.opensim.planar-leg-musculoskeletal";

export const MUSCULOSKELETAL_MUSCLES = [
  {
    key: "hip_flexor",
    label: "Hip flexor",
    short: "Hip flexor",
    forceQuantityId: "q.opensim.ms-muscle-hip-flexor-force",
    activationQuantityId: "q.opensim.ms-muscle-hip-flexor-activation",
  },
  {
    key: "hip_extensor",
    label: "Hip extensor",
    short: "Hip extensor",
    forceQuantityId: "q.opensim.ms-muscle-hip-extensor-force",
    activationQuantityId: "q.opensim.ms-muscle-hip-extensor-activation",
  },
  {
    key: "knee_extensor",
    label: "Knee extensor",
    short: "Knee extensor",
    forceQuantityId: "q.opensim.ms-muscle-knee-extensor-force",
    activationQuantityId: "q.opensim.ms-muscle-knee-extensor-activation",
  },
  {
    key: "knee_flexor",
    label: "Knee flexor",
    short: "Knee flexor",
    forceQuantityId: "q.opensim.ms-muscle-knee-flexor-force",
    activationQuantityId: "q.opensim.ms-muscle-knee-flexor-activation",
  },
  {
    key: "ankle_plantarflexor",
    label: "Ankle plantarflexor",
    short: "Ankle plantarflexor",
    forceQuantityId: "q.opensim.ms-muscle-ankle-plantarflexor-force",
    activationQuantityId: "q.opensim.ms-muscle-ankle-plantarflexor-activation",
  },
  {
    key: "ankle_dorsiflexor",
    label: "Ankle dorsiflexor",
    short: "Ankle dorsiflexor",
    forceQuantityId: "q.opensim.ms-muscle-ankle-dorsiflexor-force",
    activationQuantityId: "q.opensim.ms-muscle-ankle-dorsiflexor-activation",
  },
  {
    key: "rectus_femoris",
    label: "Rectus femoris (biarticular)",
    short: "Rectus femoris",
    forceQuantityId: "q.opensim.ms-muscle-rectus-femoris-force",
    activationQuantityId: "q.opensim.ms-muscle-rectus-femoris-activation",
  },
  {
    key: "gastrocnemius",
    label: "Gastrocnemius (biarticular)",
    short: "Gastrocnemius",
    forceQuantityId: "q.opensim.ms-muscle-gastrocnemius-force",
    activationQuantityId: "q.opensim.ms-muscle-gastrocnemius-activation",
  },
] as const;

export type MusculoskeletalMuscle = (typeof MUSCULOSKELETAL_MUSCLES)[number];
export type MusculoskeletalMuscleKey = MusculoskeletalMuscle["key"];

export const MUSCULOSKELETAL_JOINTS = [
  {
    key: "hip",
    jointName: "thigh_joint",
    coordinate: "hip_flexion",
    label: "Hip joint",
    short: "Hip",
    angleQuantityId: "q.opensim.ms-hip-flexion",
    netMomentQuantityId: "q.opensim.ms-hip-net-moment",
    reactionFxQuantityId: "q.opensim.ms-hip-joint-reaction-fx",
    reactionFyQuantityId: "q.opensim.ms-hip-joint-reaction-fy",
    reactionMomentZQuantityId: "q.opensim.ms-hip-joint-reaction-moment-z",
    reserveName: "reserve_hip_flexion",
    reserveQuantityId: "q.opensim.ms-hip-reserve-generalized-force",
  },
  {
    key: "knee",
    jointName: "shank_joint",
    coordinate: "knee_flexion",
    label: "Knee joint",
    short: "Knee",
    angleQuantityId: "q.opensim.ms-knee-flexion",
    netMomentQuantityId: "q.opensim.ms-knee-net-moment",
    reactionFxQuantityId: "q.opensim.ms-knee-joint-reaction-fx",
    reactionFyQuantityId: "q.opensim.ms-knee-joint-reaction-fy",
    reactionMomentZQuantityId: "q.opensim.ms-knee-joint-reaction-moment-z",
    reserveName: "reserve_knee_flexion",
    reserveQuantityId: "q.opensim.ms-knee-reserve-generalized-force",
  },
  {
    key: "ankle",
    jointName: "foot_joint",
    coordinate: "ankle_dorsiflexion",
    label: "Ankle joint",
    short: "Ankle",
    angleQuantityId: "q.opensim.ms-ankle-dorsiflexion",
    netMomentQuantityId: "q.opensim.ms-ankle-net-moment",
    reactionFxQuantityId: "q.opensim.ms-ankle-joint-reaction-fx",
    reactionFyQuantityId: "q.opensim.ms-ankle-joint-reaction-fy",
    reactionMomentZQuantityId: "q.opensim.ms-ankle-joint-reaction-moment-z",
    reserveName: "reserve_ankle_dorsiflexion",
    reserveQuantityId: "q.opensim.ms-ankle-reserve-generalized-force",
  },
] as const;

export type MusculoskeletalJoint = (typeof MUSCULOSKELETAL_JOINTS)[number];
export type MusculoskeletalJointKey = MusculoskeletalJoint["key"];

export function channelOfMusculoskeletal(
  view: OpenSimMusculoskeletalRunResponse,
  quantityId: string,
): OpenSimChannel | undefined {
  return view.channels.find((channel) => channel.quantity_id === quantityId);
}

export function seriesOfMusculoskeletal(
  view: OpenSimMusculoskeletalRunResponse,
  name: string,
): readonly number[] | undefined {
  return view.series.find((entry) => entry.name === name)?.values;
}

function valueAt(values: readonly number[] | undefined, frame: number): number | null {
  if (values === undefined || frame < 0 || frame >= values.length) {
    return null;
  }
  const value = values[frame];
  return value !== undefined && Number.isFinite(value) ? value : null;
}

export interface MuscleState {
  readonly activation: number | null;
  readonly forceN: number | null;
  readonly lengthM: number | null;
  readonly normalizedFiberLength: number | null;
  readonly fiberVelocityMps: number | null;
  readonly pennationAngleRad: number | null;
  readonly fiberForceN: number | null;
  readonly activeFiberForceN: number | null;
  readonly passiveFiberForceN: number | null;
  readonly momentArms: Readonly<Record<string, number | null>>;
  readonly pathP1: readonly [number, number, number] | null;
  readonly pathP2: readonly [number, number, number] | null;
}

function pointFrom(
  view: OpenSimMusculoskeletalRunResponse,
  prefix: string,
  frame: number,
): readonly [number, number, number] | null {
  const x = valueAt(seriesOfMusculoskeletal(view, `${prefix}.x`), frame);
  const y = valueAt(seriesOfMusculoskeletal(view, `${prefix}.y`), frame);
  const z = valueAt(seriesOfMusculoskeletal(view, `${prefix}.z`), frame);
  if (x === null || y === null || z === null) {
    return null;
  }
  return [x, y, z];
}

export function muscleStateAt(
  view: OpenSimMusculoskeletalRunResponse,
  muscle: MusculoskeletalMuscleKey,
  frame: number,
): MuscleState {
  const prefix = `muscle.${muscle}`;
  const momentArms: Record<string, number | null> = {};
  for (const coordinate of ["hip_flexion", "knee_flexion", "ankle_dorsiflexion"]) {
    momentArms[coordinate] = valueAt(
      seriesOfMusculoskeletal(view, `${prefix}.moment_arm.${coordinate}`),
      frame,
    );
  }
  return {
    activation: valueAt(
      channelOfMusculoskeletal(view, `q.opensim.ms-muscle-${muscle.replace(/_/g, "-")}-activation`)
        ?.values,
      frame,
    ),
    forceN: valueAt(
      channelOfMusculoskeletal(view, `q.opensim.ms-muscle-${muscle.replace(/_/g, "-")}-force`)
        ?.values,
      frame,
    ),
    lengthM: valueAt(seriesOfMusculoskeletal(view, `${prefix}.length`), frame),
    normalizedFiberLength: valueAt(
      seriesOfMusculoskeletal(view, `${prefix}.normalized_fiber_length`),
      frame,
    ),
    fiberVelocityMps: valueAt(seriesOfMusculoskeletal(view, `${prefix}.fiber_velocity`), frame),
    pennationAngleRad: valueAt(
      seriesOfMusculoskeletal(view, `${prefix}.pennation_angle`),
      frame,
    ),
    fiberForceN: valueAt(seriesOfMusculoskeletal(view, `${prefix}.fiber_force`), frame),
    activeFiberForceN: valueAt(
      seriesOfMusculoskeletal(view, `${prefix}.active_fiber_force`),
      frame,
    ),
    passiveFiberForceN: valueAt(
      seriesOfMusculoskeletal(view, `${prefix}.passive_fiber_force`),
      frame,
    ),
    momentArms,
    pathP1: pointFrom(view, `${prefix}.path.p1`, frame),
    pathP2: pointFrom(view, `${prefix}.path.p2`, frame),
  };
}

export interface JointState {
  readonly angleRad: number | null;
  readonly netMomentNm: number | null;
  readonly reactionFxN: number | null;
  readonly reactionFyN: number | null;
  readonly reactionMomentNm: number | null;
  readonly reserveGeneralizedForceNm: number | null;
  readonly reserveControl: number | null;
  readonly reactionOracleFxN: number | null;
  readonly reactionOracleFyN: number | null;
  readonly reactionOracleMomentNm: number | null;
}

export function jointStateAt(
  view: OpenSimMusculoskeletalRunResponse,
  joint: MusculoskeletalJoint,
  frame: number,
): JointState {
  return {
    angleRad: valueAt(channelOfMusculoskeletal(view, joint.angleQuantityId)?.values, frame),
    netMomentNm: valueAt(
      channelOfMusculoskeletal(view, joint.netMomentQuantityId)?.values,
      frame,
    ),
    reactionFxN: valueAt(
      channelOfMusculoskeletal(view, joint.reactionFxQuantityId)?.values,
      frame,
    ),
    reactionFyN: valueAt(
      channelOfMusculoskeletal(view, joint.reactionFyQuantityId)?.values,
      frame,
    ),
    reactionMomentNm: valueAt(
      channelOfMusculoskeletal(view, joint.reactionMomentZQuantityId)?.values,
      frame,
    ),
    reserveGeneralizedForceNm: valueAt(
      channelOfMusculoskeletal(view, joint.reserveQuantityId)?.values,
      frame,
    ),
    reserveControl: valueAt(
      seriesOfMusculoskeletal(view, `reserve.${joint.reserveName}.control`),
      frame,
    ),
    reactionOracleFxN: valueAt(
      seriesOfMusculoskeletal(view, `joint.${joint.jointName}.reaction_oracle.fx`),
      frame,
    ),
    reactionOracleFyN: valueAt(
      seriesOfMusculoskeletal(view, `joint.${joint.jointName}.reaction_oracle.fy`),
      frame,
    ),
    reactionOracleMomentNm: valueAt(
      seriesOfMusculoskeletal(view, `joint.${joint.jointName}.reaction_oracle.mz`),
      frame,
    ),
  };
}

export function alignedForMusculoskeletalComparison(
  left: OpenSimMusculoskeletalRunResponse,
  right: OpenSimMusculoskeletalRunResponse,
): boolean {
  return (
    left.rows === right.rows &&
    Math.abs(left.sample_period_s - right.sample_period_s) <= 1e-12 &&
    Math.abs(left.duration_s - right.duration_s) <= 1e-9
  );
}

export function differenceOf(
  left: readonly number[] | undefined,
  right: readonly number[] | undefined,
): number[] | null {
  if (left === undefined || right === undefined || left.length !== right.length) {
    return null;
  }
  const result: number[] = [];
  for (let index = 0; index < left.length; index += 1) {
    const a = left[index];
    const b = right[index];
    if (a === undefined || b === undefined || !Number.isFinite(a) || !Number.isFinite(b)) {
      return null;
    }
    result.push(a - b);
  }
  return result;
}

export function maxAbsDifference(
  left: readonly number[] | undefined,
  right: readonly number[] | undefined,
): number | null {
  const differences = differenceOf(left, right);
  if (differences === null || differences.length === 0) {
    return null;
  }
  return differences.reduce((best, value) => Math.max(best, Math.abs(value)), 0);
}

export function intervalStats(
  t: readonly number[],
  values: readonly number[],
  startS: number,
  endS: number,
): {
  readonly start_s: number;
  readonly end_s: number;
  readonly samples: number;
  readonly min: number;
  readonly max: number;
  readonly mean: number;
  readonly peak_to_peak: number;
  readonly impulse: number;
} | null {
  if (
    t.length === 0 ||
    t.length !== values.length ||
    !Number.isFinite(startS) ||
    !Number.isFinite(endS) ||
    startS > endS
  ) {
    return null;
  }
  const selectedT: number[] = [];
  const selected: number[] = [];
  for (let index = 0; index < t.length; index += 1) {
    const time = t[index];
    const value = values[index];
    if (
      time === undefined ||
      value === undefined ||
      !Number.isFinite(time) ||
      !Number.isFinite(value)
    ) {
      return null;
    }
    if (time >= startS - 1e-12 && time <= endS + 1e-12) {
      selectedT.push(time);
      selected.push(value);
    }
  }
  if (selected.length === 0) {
    return null;
  }
  let min = selected[0] as number;
  let max = min;
  let sum = 0;
  for (const value of selected) {
    min = Math.min(min, value);
    max = Math.max(max, value);
    sum += value;
  }
  let impulse = 0;
  for (let index = 1; index < selected.length; index += 1) {
    const previousT = selectedT[index - 1] as number;
    const currentT = selectedT[index] as number;
    const previous = selected[index - 1] as number;
    const current = selected[index] as number;
    impulse += 0.5 * (previous + current) * (currentT - previousT);
  }
  return {
    start_s: selectedT[0] as number,
    end_s: selectedT[selectedT.length - 1] as number,
    samples: selected.length,
    min,
    max,
    mean: sum / selected.length,
    peak_to_peak: max - min,
    impulse,
  };
}
